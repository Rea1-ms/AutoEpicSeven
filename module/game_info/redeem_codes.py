"""Read the public coupon records written by the announcement checker."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from module.game_info.catalog import INFO_TIMEZONE, SERVER_FAMILIES, aware_time

REDEEM_CODES_PATH = Path(__file__).resolve().parents[2] / "data" / "redeem_codes.json"


@dataclass(frozen=True)
class RedeemCode:
    code: str
    server: str
    expires_at: datetime


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise TypeError("Expected an ISO 8601 timestamp")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("Expected a timestamp with a timezone")
    return timestamp.astimezone(INFO_TIMEZONE)


def load_redeem_codes(
    path: Path = REDEEM_CODES_PATH, *, now: datetime | None = None
) -> tuple[RedeemCode, ...]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return ()

    if not isinstance(data, dict) or not isinstance(data.get("codes"), list):
        raise TypeError("Expected an object containing a codes list")

    now = aware_time(now)
    records = {}
    for entry in data["codes"]:
        if not isinstance(entry, dict):
            continue
        code, server = entry.get("code"), entry.get("server")
        if not isinstance(code, str) or not code.strip() or server not in SERVER_FAMILIES:
            continue
        records[(server, code)] = entry

    active = []
    for (server, code), entry in records.items():
        source = entry.get("source")
        if not isinstance(source, str):
            continue
        try:
            source_url = urlsplit(source)
            expires_at = _timestamp(entry.get("expires_at"))
            starts_at = entry.get("starts_at")
            opens_at = _timestamp(starts_at) if starts_at not in (None, "") else None
        except (OverflowError, TypeError, ValueError):
            continue
        if source_url.scheme != "https" or not source_url.hostname:
            continue
        if (opens_at is None or opens_at <= now) and now < expires_at:
            active.append(RedeemCode(code, server, expires_at))

    return tuple(sorted(active, key=lambda row: (row.server, row.expires_at, row.code)))
