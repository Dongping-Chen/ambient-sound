#!/usr/bin/env python3
"""Extract ambience audio from the game's UnityFS audio bundle.

Outputs:
- raw FMOD banks (.fsb) for ambience assets
- optional decoded .wav files via vgmstream (fallback to ffmpeg)
- CSV manifests for reproducibility
"""

from __future__ import annotations

import argparse
import csv
import json
import lzma
import re
import shutil
import string
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable


NAME_ALLOWED = set(string.ascii_letters + string.digits + " _-./")


@dataclass(frozen=True)
class BundleNode:
    offset: int
    size: int
    flags: int
    name: str


@dataclass(frozen=True)
class AudioEntry:
    data_pos: int
    name: str
    source: str
    offset: int
    size: int
    load_type: int
    channels: int
    frequency: int
    bits_per_sample: int
    length_sec: float


@dataclass(frozen=True)
class AmbientTarget:
    kind: str
    stem: str
    catalog_path: str


def read_cstr_file(f) -> str:
    out = bytearray()
    while True:
        c = f.read(1)
        if not c:
            raise EOFError("unexpected EOF while reading C string")
        if c == b"\x00":
            return out.decode("utf-8", "replace")
        out.extend(c)


def lz4_block_decompress(src: bytes, expected_size: int | None = None) -> bytes:
    i = 0
    out = bytearray()
    n = len(src)
    while i < n:
        token = src[i]
        i += 1

        lit_len = token >> 4
        if lit_len == 15:
            while True:
                if i >= n:
                    raise ValueError("bad lz4 stream (literal length overflow)")
                s = src[i]
                i += 1
                lit_len += s
                if s != 255:
                    break

        if i + lit_len > n:
            raise ValueError("bad lz4 stream (literal overrun)")
        out.extend(src[i : i + lit_len])
        i += lit_len

        if i >= n:
            break

        if i + 2 > n:
            raise ValueError("bad lz4 stream (missing match offset)")
        off = src[i] | (src[i + 1] << 8)
        i += 2
        if off == 0 or off > len(out):
            raise ValueError(f"bad lz4 stream (invalid offset {off})")

        match_len = token & 0x0F
        if match_len == 15:
            while True:
                if i >= n:
                    raise ValueError("bad lz4 stream (match length overflow)")
                s = src[i]
                i += 1
                match_len += s
                if s != 255:
                    break
        match_len += 4

        p = len(out) - off
        for _ in range(match_len):
            out.append(out[p])
            p += 1

    if expected_size is not None and len(out) != expected_size:
        raise ValueError(
            f"lz4 size mismatch: got {len(out)}, expected {expected_size}"
        )
    return bytes(out)


def normalize_name(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def sanitize_filename(s: str) -> str:
    keep = []
    for ch in s:
        if ch.isalnum() or ch in (" ", "_", "-", "."):
            keep.append(ch)
        else:
            keep.append("_")
    out = "".join(keep).strip().rstrip(".")
    if not out:
        out = "unnamed"
    return out


def parse_unityfs_bundle(bundle_path: Path) -> tuple[list[tuple[int, int, int]], list[BundleNode], int]:
    with bundle_path.open("rb") as f:
        sig = read_cstr_file(f)
        if sig != "UnityFS":
            raise ValueError(f"unsupported bundle signature: {sig}")

        _format_version = struct.unpack(">I", f.read(4))[0]
        _unity_version = read_cstr_file(f)
        _engine_version = read_cstr_file(f)
        _file_size, blocks_info_csize, blocks_info_usize, flags = struct.unpack(
            ">QIII", f.read(20)
        )

        blocks_info_offset = f.tell()
        if flags & 0x200:
            blocks_info_offset = (blocks_info_offset + 15) & ~15
        f.seek(blocks_info_offset)
        blocks_info_comp = f.read(blocks_info_csize)

    comp_type = flags & 0x3F
    if comp_type in (2, 3):
        blocks_info = lz4_block_decompress(blocks_info_comp, blocks_info_usize)
    elif comp_type == 1:
        blocks_info = lzma.decompress(blocks_info_comp)
        if len(blocks_info) != blocks_info_usize:
            raise ValueError("block-info LZMA size mismatch")
    elif comp_type == 0:
        blocks_info = blocks_info_comp
    else:
        raise ValueError(f"unsupported block-info compression: {comp_type}")

    p = 16  # skip hash
    block_count = struct.unpack_from(">I", blocks_info, p)[0]
    p += 4
    blocks: list[tuple[int, int, int]] = []
    for _ in range(block_count):
        u_size, c_size, b_flags = struct.unpack_from(">IIH", blocks_info, p)
        p += 10
        blocks.append((u_size, c_size, b_flags))

    node_count = struct.unpack_from(">I", blocks_info, p)[0]
    p += 4
    nodes: list[BundleNode] = []
    for _ in range(node_count):
        offset, size, n_flags = struct.unpack_from(">QQI", blocks_info, p)
        p += 20
        end = blocks_info.index(0, p)
        name = blocks_info[p:end].decode("utf-8", "replace")
        p = end + 1
        nodes.append(BundleNode(offset, size, n_flags, name))

    data_offset = blocks_info_offset + blocks_info_csize
    if flags & 0x200:
        data_offset = (data_offset + 15) & ~15
    return blocks, nodes, data_offset


def decompress_bundle_data(bundle_path: Path, blocks: list[tuple[int, int, int]], data_offset: int) -> bytes:
    out = bytearray()
    with bundle_path.open("rb") as f:
        f.seek(data_offset)
        for idx, (u_size, c_size, b_flags) in enumerate(blocks):
            chunk = f.read(c_size)
            if len(chunk) != c_size:
                raise ValueError(f"unexpected EOF while reading block {idx}")
            comp_type = b_flags & 0x3F
            if comp_type == 0:
                dec = chunk
            elif comp_type in (2, 3):
                dec = lz4_block_decompress(chunk, u_size)
            elif comp_type == 1:
                dec = lzma.decompress(chunk)
                if len(dec) != u_size:
                    raise ValueError(f"LZMA block size mismatch for block {idx}")
            else:
                raise ValueError(f"unsupported block compression {comp_type} at block {idx}")
            if len(dec) != u_size:
                raise ValueError(f"block {idx} size mismatch: got {len(dec)}, expected {u_size}")
            out.extend(dec)
    return bytes(out)


def parse_audio_entries_from_node0(node0: bytes) -> list[AudioEntry]:
    serialized_version = struct.unpack_from(">I", node0, 8)[0]
    if serialized_version < 22:
        raise ValueError(f"unsupported serialized version: {serialized_version}")

    data_offset = struct.unpack_from(">Q", node0, 32)[0]
    if data_offset <= 0 or data_offset >= len(node0):
        raise ValueError(f"bad node0 data offset: {data_offset}")
    data = node0[data_offset:]

    entries: list[AudioEntry] = []
    for pos in range(0, len(data) - 128, 4):
        try:
            name_len = struct.unpack_from("<I", data, pos)[0]
            if name_len == 0 or name_len > 256:
                continue
            if pos + 4 + name_len > len(data):
                continue

            raw_name = data[pos + 4 : pos + 4 + name_len]
            if 0 in raw_name:
                continue
            name = raw_name.decode("utf-8")
            if any(ch not in NAME_ALLOWED for ch in name):
                continue

            p = pos + 4 + name_len
            p = (p + 3) & ~3

            load_type, channels, frequency, bits = struct.unpack_from("<iiii", data, p)
            p += 16
            length_sec = struct.unpack_from("<f", data, p)[0]
            p += 4

            is_tracker = data[p]
            p += 1
            p = (p + 3) & ~3

            _subsound = struct.unpack_from("<i", data, p)[0]
            p += 4

            preload, load_bg, legacy_3d = data[p], data[p + 1], data[p + 2]
            p += 3
            p = (p + 3) & ~3

            source_len = struct.unpack_from("<I", data, p)[0]
            p += 4
            if source_len == 0 or source_len > 512 or p + source_len > len(data):
                continue
            source = data[p : p + source_len].decode("utf-8")
            p += source_len
            p = (p + 3) & ~3

            offset = struct.unpack_from("<Q", data, p)[0]
            p += 8
            size = struct.unpack_from("<Q", data, p)[0]
            p += 8
            _compression_format = struct.unpack_from("<i", data, p)[0]
            p += 4
        except Exception:
            continue

        if not source.startswith("archive:/CAB-") or not source.endswith(".resource"):
            continue
        if size <= 0:
            continue
        if channels <= 0 or channels > 8:
            continue
        if frequency < 4_000 or frequency > 192_000:
            continue
        if bits <= 0 or bits > 64:
            continue
        if load_type < 0 or load_type > 5:
            continue
        if not (0 <= is_tracker <= 1 and 0 <= preload <= 1 and 0 <= load_bg <= 1 and 0 <= legacy_3d <= 1):
            continue

        entries.append(
            AudioEntry(
                data_pos=pos,
                name=name,
                source=source,
                offset=offset,
                size=size,
                load_type=load_type,
                channels=channels,
                frequency=frequency,
                bits_per_sample=bits,
                length_sec=length_sec,
            )
        )

    # Deduplicate by (offset,size), keep earliest metadata position.
    best: dict[tuple[int, int], AudioEntry] = {}
    for e in entries:
        key = (e.offset, e.size)
        prev = best.get(key)
        if prev is None or e.data_pos < prev.data_pos:
            best[key] = e
    return sorted(best.values(), key=lambda x: x.offset)


def parse_ambient_targets(catalog_path: Path) -> list[AmbientTarget]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    internal_ids: Iterable[str] = catalog.get("m_InternalIds", [])
    targets: list[AmbientTarget] = []
    for item in internal_ids:
        if "/Audio/AmbientBGM/" in item:
            stem = PurePosixPath(item).stem
            targets.append(AmbientTarget("AmbientBGM", stem, item))
        elif "/Audio/AmbientSE/" in item:
            stem = PurePosixPath(item).stem
            targets.append(AmbientTarget("AmbientSE", stem, item))
    return targets


def match_targets_to_entries(targets: list[AmbientTarget], entries: list[AudioEntry]) -> tuple[list[tuple[AmbientTarget, AudioEntry]], list[AmbientTarget]]:
    by_exact = {e.name: e for e in entries}

    by_norm: dict[str, list[AudioEntry]] = {}
    for e in entries:
        by_norm.setdefault(normalize_name(e.name), []).append(e)

    matched: list[tuple[AmbientTarget, AudioEntry]] = []
    missing: list[AmbientTarget] = []
    for t in targets:
        if t.stem in by_exact:
            matched.append((t, by_exact[t.stem]))
            continue

        norm = normalize_name(t.stem)
        exact_norm = by_norm.get(norm, [])
        if len(exact_norm) == 1:
            matched.append((t, exact_norm[0]))
            continue

        fuzzy = [e for e in entries if norm in normalize_name(e.name) or normalize_name(e.name) in norm]
        if len(fuzzy) == 1:
            matched.append((t, fuzzy[0]))
            continue

        missing.append(t)

    return matched, missing


def extract_fsb_files(
    matched: list[tuple[AmbientTarget, AudioEntry]],
    resource_blob: bytes,
    output_dir: Path,
    convert_wav: bool,
    decoder: tuple[str, list[str]] | None,
) -> list[dict[str, str | int | float]]:
    fsb_dir = output_dir / "fsb"
    wav_dir = output_dir / "wav"
    fsb_dir.mkdir(parents=True, exist_ok=True)
    if convert_wav:
        wav_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, str | int | float]] = []
    used_paths: set[Path] = set()
    for target, entry in matched:
        if entry.offset + entry.size > len(resource_blob):
            raise ValueError(f"entry out of range: {entry.name}")
        chunk = resource_blob[entry.offset : entry.offset + entry.size]
        if chunk[:4] != b"FSB5":
            raise ValueError(f"entry is not FSB5: {entry.name}")

        base_name = sanitize_filename(target.stem)
        fsb_name = f"{base_name}.fsb"
        fsb_path = fsb_dir / fsb_name

        suffix_id = 2
        while fsb_path in used_paths:
            fsb_path = fsb_dir / f"{base_name}__{suffix_id}.fsb"
            suffix_id += 1
        used_paths.add(fsb_path)

        fsb_path.write_bytes(chunk)

        wav_path_str = ""
        wav_status = "skipped"
        wav_decoder = ""
        if convert_wav:
            wav_path = wav_dir / (fsb_path.stem + ".wav")
            wav_status, wav_decoder = decode_fsb_to_wav(
                fsb_path=fsb_path,
                wav_path=wav_path,
                decoder=decoder,
            )
            if wav_status == "ok":
                wav_path_str = str(wav_path)

        rows.append(
            {
                "kind": target.kind,
                "catalog_stem": target.stem,
                "catalog_path": target.catalog_path,
                "entry_name": entry.name,
                "entry_offset": entry.offset,
                "entry_size": entry.size,
                "entry_length_sec": round(entry.length_sec, 6),
                "entry_channels": entry.channels,
                "entry_frequency": entry.frequency,
                "entry_bits": entry.bits_per_sample,
                "fsb_path": str(fsb_path),
                "wav_path": wav_path_str,
                "wav_status": wav_status,
                "wav_decoder": wav_decoder,
            }
        )
    return rows


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def find_wav_decoder() -> tuple[str, list[str]] | None:
    """Return decoder name and argv prefix."""
    local_vgm = Path("tools/third_party/vgmstream/dist/vgmstream-cli.exe")
    if local_vgm.exists():
        return ("vgmstream", [str(local_vgm)])

    path_vgm = shutil.which("vgmstream-cli")
    if path_vgm:
        return ("vgmstream", [path_vgm])

    path_ffmpeg = shutil.which("ffmpeg")
    if path_ffmpeg:
        return ("ffmpeg", [path_ffmpeg])

    return None


def decode_fsb_to_wav(
    fsb_path: Path,
    wav_path: Path,
    decoder: tuple[str, list[str]] | None,
) -> tuple[str, str]:
    """Decode FSB to WAV and return (status, decoder_name)."""
    if decoder is None:
        return ("failed", "")

    dec_name, dec_argv = decoder
    if dec_name == "vgmstream":
        cmd = [*dec_argv, "-i", "-o", str(wav_path), str(fsb_path)]
    elif dec_name == "ffmpeg":
        cmd = [
            *dec_argv,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(fsb_path),
            str(wav_path),
        ]
    else:
        return ("failed", dec_name)

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode == 0 and wav_path.exists():
        return ("ok", dec_name)

    # Fallback once to ffmpeg if vgmstream fails.
    if dec_name == "vgmstream":
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            cmd2 = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(fsb_path),
                str(wav_path),
            ]
            proc2 = subprocess.run(cmd2, capture_output=True, text=True)
            if proc2.returncode == 0 and wav_path.exists():
                return ("ok", "ffmpeg")

    return ("failed", dec_name)


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract ambience audio from UnityFS bundle")
    parser.add_argument(
        "--bundle",
        default=r"Chill With You_Data/StreamingAssets/aa/StandaloneWindows64/audio_assets_all_f4864cc9d3a4fa612bab728da6632a0b.bundle",
        help="Path to audio asset bundle",
    )
    parser.add_argument(
        "--catalog",
        default=r"Chill With You_Data/StreamingAssets/aa/catalog.json",
        help="Path to Addressables catalog.json",
    )
    parser.add_argument(
        "--output",
        default=r"analysis/ambient/unpacked_ambience",
        help="Output directory for extracted ambience assets",
    )
    parser.add_argument(
        "--no-wav",
        action="store_true",
        help="Skip conversion to wav (keep only .fsb)",
    )
    args = parser.parse_args()

    bundle_path = Path(args.bundle)
    catalog_path = Path(args.catalog)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    blocks, nodes, data_offset = parse_unityfs_bundle(bundle_path)
    if len(nodes) < 2:
        raise ValueError("expected at least two bundle nodes (metadata and .resource)")

    data_blob = decompress_bundle_data(bundle_path, blocks, data_offset)

    node0 = None
    resource = None
    for n in nodes:
        chunk = data_blob[n.offset : n.offset + n.size]
        if n.name.endswith(".resource"):
            resource = chunk
        else:
            node0 = chunk
    if node0 is None or resource is None:
        raise ValueError("failed to locate metadata node or .resource node")

    entries = parse_audio_entries_from_node0(node0)
    # Keep only entries that map to valid bytes in resource and are FSB5.
    entries = [
        e
        for e in entries
        if e.offset + e.size <= len(resource) and resource[e.offset : e.offset + 4] == b"FSB5"
    ]

    targets = parse_ambient_targets(catalog_path)
    matched, missing = match_targets_to_entries(targets, entries)
    decoder = None if args.no_wav else find_wav_decoder()

    rows = extract_fsb_files(
        matched=matched,
        resource_blob=resource,
        output_dir=output_dir,
        convert_wav=(not args.no_wav),
        decoder=decoder,
    )

    write_csv(output_dir / "ambience_manifest.csv", rows)

    all_rows = [
        {
            "entry_name": e.name,
            "offset": e.offset,
            "size": e.size,
            "length_sec": round(e.length_sec, 6),
            "channels": e.channels,
            "frequency": e.frequency,
            "bits": e.bits_per_sample,
        }
        for e in entries
    ]
    write_csv(output_dir / "all_audio_entries_in_bundle.csv", all_rows)

    summary = {
        "bundle": str(bundle_path),
        "catalog": str(catalog_path),
        "output_dir": str(output_dir),
        "wav_decoder_selected": (decoder[0] if decoder else ""),
        "total_audio_entries_in_bundle": len(entries),
        "ambient_targets_from_catalog": len(targets),
        "ambient_matched": len(matched),
        "ambient_missing": len(missing),
        "ambient_missing_items": [m.stem for m in missing],
    }
    (output_dir / "extract_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
