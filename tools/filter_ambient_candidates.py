#!/usr/bin/env python3
"""Filter extracted ambience assets into a cleaner ambient-focused subset."""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from pathlib import Path


def load_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def ensure_clean_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def copy_if_exists(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    ensure_clean_dir(dst.parent)
    shutil.copy2(src, dst)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Filter ambience candidates from extracted assets")
    parser.add_argument(
        "--manifest",
        default=r"analysis/ambient/unpacked_ambience/ambience_manifest.csv",
        help="Path to ambience manifest CSV",
    )
    parser.add_argument(
        "--source-root",
        default=r"analysis/ambient/unpacked_ambience",
        help="Root directory containing fsb/ and wav/",
    )
    parser.add_argument(
        "--output",
        default=r"analysis/ambient/unpacked_ambience/filtered_ambient",
        help="Output directory for filtered ambience subset",
    )
    parser.add_argument(
        "--ambient-se-min-seconds",
        type=float,
        default=6.0,
        help="Minimum duration to keep AmbientSE item",
    )
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    source_root = Path(args.source_root)
    output_root = Path(args.output)
    out_fsb = output_root / "fsb"
    out_wav = output_root / "wav"
    ensure_clean_dir(out_fsb)
    ensure_clean_dir(out_wav)

    rows = load_manifest(manifest_path)
    excluded_bgm_exact = {"GameDemoLock"}

    keep_rows: list[dict[str, str]] = []
    drop_rows: list[dict[str, str]] = []

    for row in rows:
        kind = row["kind"]
        stem = row["catalog_stem"]
        length_sec = float(row["entry_length_sec"])

        keep = False
        reason = ""
        if kind == "AmbientBGM":
            if stem in excluded_bgm_exact:
                keep = False
                reason = "exclude_exact_name"
            else:
                keep = True
                reason = "ambient_bgm_keep"
        elif kind == "AmbientSE":
            if length_sec >= args.ambient_se_min_seconds:
                keep = True
                reason = f"ambient_se_duration>={args.ambient_se_min_seconds:g}s"
            else:
                keep = False
                reason = f"ambient_se_duration<{args.ambient_se_min_seconds:g}s"
        else:
            keep = False
            reason = "unknown_kind"

        row2 = dict(row)
        row2["filter_reason"] = reason
        if keep:
            keep_rows.append(row2)
            fsb_src = source_root / "fsb" / f"{stem}.fsb"
            wav_src = source_root / "wav" / f"{stem}.wav"
            copy_if_exists(fsb_src, out_fsb / f"{stem}.fsb")
            copy_if_exists(wav_src, out_wav / f"{stem}.wav")
        else:
            drop_rows.append(row2)

    keep_csv = output_root / "filtered_keep.csv"
    drop_csv = output_root / "filtered_drop.csv"
    if keep_rows:
        with keep_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(keep_rows[0].keys()))
            w.writeheader()
            w.writerows(keep_rows)
    else:
        keep_csv.write_text("", encoding="utf-8")

    if drop_rows:
        with drop_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(drop_rows[0].keys()))
            w.writeheader()
            w.writerows(drop_rows)
    else:
        drop_csv.write_text("", encoding="utf-8")

    summary = {
        "manifest": str(manifest_path),
        "source_root": str(source_root),
        "output_root": str(output_root),
        "ambient_se_min_seconds": args.ambient_se_min_seconds,
        "total_input": len(rows),
        "kept": len(keep_rows),
        "dropped": len(drop_rows),
        "kept_bgm": sum(1 for r in keep_rows if r["kind"] == "AmbientBGM"),
        "kept_se": sum(1 for r in keep_rows if r["kind"] == "AmbientSE"),
        "dropped_bgm": sum(1 for r in drop_rows if r["kind"] == "AmbientBGM"),
        "dropped_se": sum(1 for r in drop_rows if r["kind"] == "AmbientSE"),
    }
    (output_root / "filter_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
