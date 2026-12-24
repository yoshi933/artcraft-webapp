#!/usr/bin/env python3
"""Release ZIP を検査して安全に展開する。

- 絶対パス、ドライブレター、".." を含むエントリ(Zip Slip)を拒否する
- シンボリックリンクのエントリを拒否する
- 展開後の合計サイズが上限を超えたら拒否する
- ZIP 直下のディレクトリが 1 つだけなら、その階層を取り除いて展開する

使い方:
    extract_app.py --zip filmcraft.zip --dest public/apps/filmcraft \
        --max-bytes 1073741824
"""

from __future__ import annotations

import argparse
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path, PurePosixPath

CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
DRIVE_RE = re.compile(r"^[A-Za-z]:")
IGNORED_TOP_LEVEL = {"__MACOSX"}


class ExtractError(Exception):
    pass


def _normalize(info: zipfile.ZipInfo, max_bytes: int) -> tuple[list[str], bool]:
    """エントリ名を検証し、パス構成要素とディレクトリかどうかを返す。"""
    raw = info.filename.replace("\\", "/")
    if CONTROL_RE.search(raw):
        raise ExtractError(f"制御文字を含むエントリです: {info.filename!r}")
    if raw.startswith("/") or DRIVE_RE.match(raw):
        raise ExtractError(f"絶対パスのエントリです: {info.filename!r}")

    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ExtractError(f"'..' を含むエントリです: {info.filename!r}")

    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise ExtractError(f"シンボリックリンクのエントリです: {info.filename!r}")

    if info.file_size > max_bytes:
        raise ExtractError(f"エントリが大きすぎます: {info.filename!r}")

    is_dir = raw.endswith("/") or stat.S_ISDIR(mode)
    return parts, is_dir


def extract(zip_path: Path, dest: Path, max_bytes: int) -> tuple[int, int]:
    if not zip_path.is_file():
        raise ExtractError(f"ZIP が見つかりません: {zip_path}")

    with zipfile.ZipFile(zip_path) as archive:
        entries: list[tuple[zipfile.ZipInfo, list[str]]] = []
        total = 0
        for info in archive.infolist():
            parts, is_dir = _normalize(info, max_bytes)
            if not parts:
                continue
            if parts[0] in IGNORED_TOP_LEVEL:
                continue
            if not is_dir:
                total += info.file_size
                if total > max_bytes:
                    raise ExtractError(
                        f"展開後の合計サイズが上限 {max_bytes} バイトを超えます"
                    )
                entries.append((info, parts))

        if not entries:
            raise ExtractError("ZIP にファイルが含まれていません")

        first_parts = {parts[0] for _, parts in entries}
        strip_root = len(first_parts) == 1 and all(
            len(parts) >= 2 for _, parts in entries
        )

        dest_root = dest.resolve()
        written = 0
        for info, parts in entries:
            relative = parts[1:] if strip_root else parts
            if not relative:
                continue
            target = PurePosixPath(*relative)
            if target.is_absolute() or ".." in target.parts:
                raise ExtractError(f"展開先が不正です: {info.filename!r}")
            path = (dest_root / Path(*target.parts)).resolve()
            if path != dest_root and dest_root not in path.parents:
                raise ExtractError(f"展開先の外を指すエントリです: {info.filename!r}")
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(path, "wb") as handle:
                shutil.copyfileobj(source, handle, length=1024 * 1024)
            written += 1

    return written, total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Release ZIP の検査と展開")
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--max-bytes", type=int, default=1024 * 1024 * 1024)
    args = parser.parse_args(argv)

    try:
        args.dest.mkdir(parents=True, exist_ok=True)
        written, total = extract(args.zip, args.dest, args.max_bytes)
    except (ExtractError, zipfile.BadZipFile, OSError) as exc:
        print(f"error: {args.zip.name}: {exc}", file=sys.stderr)
        return 1

    print(f"  extracted {written} files ({total / (1024 * 1024):.1f} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
