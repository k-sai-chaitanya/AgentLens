#!/usr/bin/env python
"""Build golden import files from the extracted prototype transcripts.

Legacy content sample: the checked-in batch under tests/fixtures/generated is engine-generated
(`agentlens fixtures --run <scenario>`); re-run this script only to refresh the golden pair.

The console and the engine share one data set. These files are the on-disk version of it, so a
reviewer can run `agentlens ingest --file tests/fixtures/golden/support_sample.csv` without a UI.

Usage: python tools/make-golden.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tests" / "fixtures" / "transcripts.json"
OUT = ROOT / "tests" / "fixtures" / "golden"

PREFIX = {"user": "User", "assistant": "Assistant", "system": "System"}


def main() -> int:
    transcripts = json.loads(SOURCE.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)

    csv_path = OUT / "support_sample.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["conversation_id", "role", "message", "agent_id", "agent_version", "intent", "user_feedback"]
        )
        for conversation_id, transcript in transcripts.items():
            for turn in transcript["turns"]:
                writer.writerow(
                    [conversation_id, turn["r"], turn["t"], "it-helpdesk", "1.5", "support", ""]
                )

    first = next(iter(transcripts.items()))
    txt_path = OUT / "support_sample.txt"
    txt_path.write_text(
        "\n".join(f"{PREFIX[turn['r']]}: {turn['t']}" for turn in first[1]["turns"]) + "\n",
        encoding="utf-8",
    )

    print(f"wrote {csv_path.relative_to(ROOT)} and {txt_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
