"""Merge the two chronological LONG shadow replay chunks into one holdout."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

# Running `python tools/merge_replay_chunks.py` puts tools/ on sys.path,
# not the repository root. Add the root explicitly so package imports work
# both from the repository root and when invoked by an absolute script path.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools import historical_replay as replay


EXPECTED_DAYS = 30
EXPECTED_OFFSETS = {35, 65}


def combine_payloads(payloads: list[dict]) -> dict:
    if len(payloads) != 2:
        raise ValueError("expected_exactly_two_replay_chunks")

    metadata = [payload.get("metadata", {}) for payload in payloads]
    if any(item.get("replay_direction") != "LONG" for item in metadata):
        raise ValueError("all_chunks_must_be_long_only")
    if any(int(item.get("days", 0)) != EXPECTED_DAYS for item in metadata):
        raise ValueError("each_chunk_must_cover_30_days")
    offsets = {int(item.get("end_offset_days", -1)) for item in metadata}
    if offsets != EXPECTED_OFFSETS:
        raise ValueError("unexpected_chunk_offsets")

    ordered = sorted(payloads, key=lambda item: pd.Timestamp(item["metadata"]["start"]))
    older_meta, newer_meta = ordered[0]["metadata"], ordered[1]["metadata"]
    if pd.Timestamp(older_meta["end"]) != pd.Timestamp(newer_meta["start"]):
        raise ValueError("replay_chunks_are_not_contiguous")

    rows, seen = [], set()
    for payload in ordered:
        for row in payload.get("results", []):
            key = (row.get("replay_time"), row.get("symbol"), row.get("direction"))
            if None in key:
                raise ValueError("replay_row_missing_deduplication_key")
            if key in seen:
                raise ValueError(f"duplicate_replay_signal:{key}")
            seen.add(key)
            rows.append(row)
    rows.sort(key=lambda row: (row["replay_time"], row["symbol"], row["direction"]))

    replay.DAYS = EXPECTED_DAYS * 2
    combined_metadata = dict(newer_meta)
    combined_metadata.update({
        "start": older_meta["start"],
        "end": newer_meta["end"],
        "days": EXPECTED_DAYS * 2,
        "end_offset_days": None,
        "chunks": [
            {"start": older_meta["start"], "end": older_meta["end"], "end_offset_days": older_meta["end_offset_days"]},
            {"start": newer_meta["start"], "end": newer_meta["end"], "end_offset_days": newer_meta["end_offset_days"]},
        ],
        "chunk_merge_policy": "contiguous 30-day windows; exclusive chunk starts; duplicate signal keys rejected",
    })
    return {"metadata": combined_metadata, "summary": replay.summarize(rows), "results": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output", default="backtest_results_60d.json")
    args = parser.parse_args()
    files = sorted(Path(args.input_dir).glob("*/backtest_results.json"))
    if len(files) != 2:
        raise SystemExit(f"expected_two_chunk_result_files_found_{len(files)}")
    payloads = [json.loads(path.read_text(encoding="utf-8")) for path in files]
    combined = combine_payloads(payloads)
    Path(args.output).write_text(json.dumps(combined, indent=2, default=str), encoding="utf-8")
    print(json.dumps(combined["summary"], indent=2))
    print(f"COMBINED_RESULT_FILE={args.output}")


if __name__ == "__main__":
    main()
