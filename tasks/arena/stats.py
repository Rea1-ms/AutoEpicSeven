"""Persistent statistics for real Arena opponents.

Each completed fight with a real opponent appends one JSON object to
``config/arena_stats/<profile>.jsonl``.  The record keeps the visible enemy
levels, the heuristic estimate, our Team CP, Arena rating before/after and the
inferred outcome.  The data is intentionally append-only so it survives crashes
and can later be analysed to calibrate the estimate.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tasks.arena.real_opponents import RealOpponent


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STATS_DIR = ROOT / "config" / "arena_stats"
SCHEMA_VERSION = 1
CHANCE_BUCKETS = ((0, 49), (50, 59), (60, 69), (70, 79), (80, 89), (90, 100))
LEVEL_SUM_BUCKETS = ((0, 30), (31, 60), (61, 120), (121, 180), (181, 240), (241, 999))


def _safe_profile_name(name: str | None) -> str:
    text = str(name or "default").strip() or "default"
    for char in '<>:"/\\|?*':
        text = text.replace(char, "_")
    return text


def stats_path(config_name: str | None, stats_dir: str | Path | None = None) -> Path:
    base = Path(stats_dir) if stats_dir is not None else DEFAULT_STATS_DIR
    return base / f"{_safe_profile_name(config_name)}.jsonl"


def _infer_arena_outcome(
    rating_before: int | None, rating_after: int | None
) -> str:
    if rating_before is None or rating_after is None:
        return "unknown"
    if rating_after > rating_before:
        return "win"
    if rating_after < rating_before:
        return "loss"
    return "unknown"


def build_record(
    config_name: str,
    opponent: RealOpponent,
    min_win_chance: int,
    own_team_cp: int | None,
    rating_before: int | None,
    rating_after: int | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    levels = [int(level) for level in opponent.levels]
    delta = (
        rating_after - rating_before
        if rating_before is not None and rating_after is not None
        else None
    )
    timestamp = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp": timestamp,
        "config": config_name,
        "opponent_name": opponent.name,
        "opponent_index": opponent.index,
        "opponent_points": opponent.points,
        "levels": levels,
        "hero_count": len(levels),
        "level_sum": sum(levels),
        "level_max": max(levels) if levels else 0,
        "level60_count": sum(1 for level in levels if level >= 60),
        "own_team_cp": own_team_cp,
        "win_chance_estimate": int(opponent.win_chance),
        "min_win_chance": int(min_win_chance),
        "rating_before": rating_before,
        "rating_after": rating_after,
        "rating_delta": delta,
        "outcome": _infer_arena_outcome(rating_before, rating_after),
    }


def append_record(
    record: dict[str, Any],
    config_name: str | None,
    stats_dir: str | Path | None = None,
) -> Path:
    path = stats_path(config_name, stats_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def record_real_battle(
    config_name: str,
    opponent: RealOpponent,
    min_win_chance: int,
    own_team_cp: int | None,
    rating_before: int | None,
    rating_after: int | None,
    stats_dir: str | Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    record = build_record(
        config_name=config_name,
        opponent=opponent,
        min_win_chance=min_win_chance,
        own_team_cp=own_team_cp,
        rating_before=rating_before,
        rating_after=rating_after,
        now=now,
    )
    append_record(record, config_name, stats_dir)
    return record


def load_records(
    config_name: str | None, stats_dir: str | Path | None = None
) -> list[dict[str, Any]]:
    path = stats_path(config_name, stats_dir)
    if not path.exists():
        return []
    records = []
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def _rate(wins: int, total: int) -> float | None:
    return round(100.0 * wins / total, 1) if total else None


def _bucket_summary(known: list[dict[str, Any]], bucket_field, buckets) -> list[dict[str, Any]]:
    result = []
    for low, high in buckets:
        items = [
            record
            for record in known
            if isinstance(record.get(bucket_field), (int, float))
            and low <= record[bucket_field] <= high
        ]
        wins = sum(1 for record in items if record.get("outcome") == "win")
        predictions = [
            float(record["win_chance_estimate"])
            for record in items
            if isinstance(record.get("win_chance_estimate"), (int, float))
        ]
        result.append(
            {
                "label": f"{low}–{high}" if high < 999 else f"{low}+",
                "low": low,
                "high": high,
                "total": len(items),
                "wins": wins,
                "losses": len(items) - wins,
                "observed_win_rate": _rate(wins, len(items)),
                "mean_predicted_win_chance": (
                    round(sum(predictions) / len(predictions), 1)
                    if predictions
                    else None
                ),
            }
        )
    return result


def summarize_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    known = [record for record in records if record.get("outcome") in ("win", "loss")]
    wins = sum(1 for record in known if record.get("outcome") == "win")
    losses = len(known) - wins
    predictions = [
        float(record["win_chance_estimate"])
        for record in known
        if isinstance(record.get("win_chance_estimate"), (int, float))
    ]
    brier_values = [
        (float(record["win_chance_estimate"]) / 100.0
         - (1.0 if record.get("outcome") == "win" else 0.0)) ** 2
        for record in known
        if isinstance(record.get("win_chance_estimate"), (int, float))
    ]
    return {
        "total": len(records),
        "wins": wins,
        "losses": losses,
        "unknown": len(records) - len(known),
        "complete_outcomes": len(known),
        "observed_win_rate": _rate(wins, len(known)),
        "mean_predicted_win_chance": (
            round(sum(predictions) / len(predictions), 1) if predictions else None
        ),
        "brier_score": (
            round(sum(brier_values) / len(brier_values), 4) if brier_values else None
        ),
        "chance_buckets": _bucket_summary(
            known, "win_chance_estimate", CHANCE_BUCKETS
        ),
        "level_sum_buckets": _bucket_summary(known, "level_sum", LEVEL_SUM_BUCKETS),
        "own_team_cp_known": sum(
            1 for record in records if isinstance(record.get("own_team_cp"), int)
        ),
    }


def format_summary(
    config_name: str | None, summary: dict[str, Any], path: Path | None = None
) -> str:
    lines = [f"Статистика Arena Real — профиль {config_name or 'default'}"]
    if path is not None:
        lines.append(f"Файл: {path}")
    lines.append(
        f"Записей: {summary['total']} | побед: {summary['wins']} | "
        f"поражений: {summary['losses']} | без результата: {summary['unknown']}"
    )
    if not summary["complete_outcomes"]:
        lines.append(
            "Полных результатов пока нет. Статистика начнёт копиться "
            "при следующих боях с реальными соперниками."
        )
        return "\n".join(lines)

    observed = summary["observed_win_rate"]
    predicted = summary["mean_predicted_win_chance"]
    lines.append(
        f"Факт побед: {observed}% | средняя оценка: {predicted}% | "
        f"Brier: {summary['brier_score']} (меньше — лучше)"
    )
    lines.append("")
    lines.append("По оценке шанса победы:")
    lines.append("  диапазон   боёв  побед  пораж.  факт %   средняя оценка %")
    for item in summary["chance_buckets"]:
        if not item["total"]:
            continue
        lines.append(
            f"  {item['label']:>8}%  {item['total']:>4}  {item['wins']:>5}  "
            f"{item['losses']:>6}  {str(item['observed_win_rate']):>6}  "
            f"{str(item['mean_predicted_win_chance']):>16}"
        )
    lines.append("")
    lines.append("По сумме уровней защитных героев:")
    lines.append("  диапазон       боёв  побед  пораж.  факт %   средняя оценка %")
    for item in summary["level_sum_buckets"]:
        if not item["total"]:
            continue
        lines.append(
            f"  {item['label']:>10}  {item['total']:>4}  {item['wins']:>5}  "
            f"{item['losses']:>6}  {str(item['observed_win_rate']):>6}  "
            f"{str(item['mean_predicted_win_chance']):>16}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Показать статистику Arena Real")
    parser.add_argument("--config", default="en_dev", help="имя профиля (config/<name>.json)")
    parser.add_argument("--stats-dir", default=None, help="папка со статистикой")
    parser.add_argument("--json", action="store_true", help="вывести сводку в JSON")
    args = parser.parse_args(argv)
    records = load_records(args.config, args.stats_dir)
    summary = summarize_records(records)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(
            format_summary(
                args.config, summary, path=stats_path(args.config, args.stats_dir)
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
