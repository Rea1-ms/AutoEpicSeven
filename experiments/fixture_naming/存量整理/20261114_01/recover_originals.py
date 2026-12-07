"""Extract original JSON literals from a successful recorded write, without replaying code."""

import json
import re
from pathlib import Path

from run_tools import RUN, digest, write_new

log = Path("C:/Users/rea1m/.codex/sessions/2026/11/15/rollout-2026-11-15T01-00-38-01a1db00-fe96-7ba3-95bd-c5686321b2e6.jsonl")
record = None
for line_number, line in enumerate(log.open(encoding="utf-8"), 1):
    entry = json.loads(line)
    item = entry.get("payload", {}).get("item", {})
    if item.get("type") != "CommandExecution" or item.get("exit_code") != 0:
        continue
    command = item.get("command", [])
    if not command:
        continue
    text = command[-1]
    if "equipment_reroll_two_locks_01.png" not in text or "fixture_0255" not in text:
        continue
    matches = re.findall(r"\$items \+= ,@\('(025[1-5])',@'\r?\n(\{.*?\})\r?\n'@\)", text, re.S)
    if len(matches) == 5:
        record = (line_number, entry, item, matches)
        break
if record is None:
    raise RuntimeError("No successful original write found; nothing reconstructed")
line_number, entry, item, matches = record
recovered = []
for number, literal in matches:
    data = json.loads(literal)
    sid = f"fixture_{number}"
    assert data["sample_id"] == sid
    path = RUN / "batches" / "batch_06" / "workers" / sid / "original_proposal_recovered.json"
    with path.open("xb") as stream:
        stream.write(literal.encode("utf-8"))
    recovered.append({"sample_id": sid, "path": path.relative_to(RUN).as_posix(), "sha256": digest(path)})
write_new(RUN / "original_proposal_recovery.json", {
    "source_log": str(log),
    "source_line": line_number,
    "source_timestamp_utc": entry["timestamp"],
    "source_command_id": item["id"],
    "source_exit_code": item["exit_code"],
    "original_author_agent": "/root/fixture_0151_author_retry",
    "method": "直接解析成功命令中的 PowerShell 单引号 here-string 原文；未执行日志代码，未重新生成内容。原命令以 UTF-8 无 BOM 写入，不额外追加换行。",
    "status": "original_literals_recovered_current_proposals_unchanged",
    "recovered": recovered,
})
print(json.dumps({"recovered_originals": len(recovered), "source_line": line_number}))
