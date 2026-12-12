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
EXPECTED_OFFSETS = {35, 65, 95}


def combine_payloads(payloads: list[dict]) -> dict:
    if len(payloads) not in {2, 3}:
        raise ValueError("expected_two_or_three_replay_chunks")

    metadata = [payload.get("metadata", {}) for payload in payloads]
    if any(item.get("replay_direction") != "LONG" for item in metadata):
        raise ValueError("all_chunks_must_be_long_only")
    if any(int(item.get("days", 0)) != EXPECTED_DAYS for item in metadata):
        raise ValueError("each_chunk_must_cover_30_days")
    offsets = {int(item.get("end_offset_days", -1)) for item in metadata}
    expected_offsets = {35, 65} if len(payloads) == 2 else EXPECTED_OFFSETS
    if offsets != expected_offsets:
        raise ValueError("unexpected_chunk_offsets")

    ordered = sorted(payloads, key=lambda item: pd.Timestamp(item["metadata"]["start"]))
    for left, right in zip(ordered, ordered[1:]):
        if pd.Timestamp(left["metadata"]["end"]) != pd.Timestamp(right["metadata"]["start"]):
            raise ValueError("replay_chunks_are_not_contiguous")
    older_meta, newer_meta = ordered[0]["metadata"], ordered[-1]["metadata"]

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

    total_days = EXPECTED_DAYS * len(ordered)
    replay.DAYS = total_days
    combined_metadata = dict(newer_meta)
    combined_metadata.update({
        "start": older_meta["start"],
        "end": newer_meta["end"],
        "days": total_days,
        "end_offset_days": None,
        "chunks": [
            {"start": item["metadata"]["start"], "end": item["metadata"]["end"],
             "end_offset_days": item["metadata"]["end_offset_days"]}
            for item in ordered
        ],
        "chunk_merge_policy": "contiguous 30-day windows; exclusive chunk starts; duplicate signal keys rejected",
    })
    funnel_rows = [
        {"chunk_index": index, **item}
        for index, payload in enumerate(ordered)
        for item in payload.get("candidate_funnel", [])
    ]
    combined_metadata["candidate_funnel_scans"] = len(funnel_rows)
    return {"metadata": combined_metadata, "summary": replay.summarize(rows),
            "candidate_funnel": funnel_rows, "results": rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output", default="backtest_results_60d.json")
    args = parser.parse_args()
    files = sorted(Path(args.input_dir).glob("*/backtest_results.json"))
    if len(files) not in {2, 3}:
        raise SystemExit(f"expected_two_or_three_chunk_result_files_found_{len(files)}")
    payloads = [json.loads(path.read_text(encoding="utf-8")) for path in files]
    combined = combine_payloads(payloads)
    Path(args.output).write_text(json.dumps(combined, indent=2, default=str), encoding="utf-8")
    print(json.dumps(combined["summary"], indent=2))
    print(f"COMBINED_RESULT_FILE={args.output}")


if __name__ == "__main__":
    main()
