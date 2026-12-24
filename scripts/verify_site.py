#!/usr/bin/env python3
"""生成済み public/ を公開前検査する。

検査項目:
- アプリ数が下限以上
- 各 apps/<slug>/ に index.html、.wasm、JavaScript がある
- ルート index.html の全リンク先が存在する
- 404.html がある
- アプリの index.html に http://localhost や file:// が残っていない

使い方:
    verify_site.py --out public --min-apps 15
"""

from __future__ import annotations

import argparse
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

BAD_REFERENCE_RE = re.compile(r"http://localhost|file://")


class _LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        for key, value in attrs:
            if key == "href" and value:
                self.links.append(value)


def _first_file(root: Path, pattern: str) -> Path | None:
    for path in root.rglob(pattern):
        if path.is_file():
            return path
    return None


def _first_wasm(root: Path) -> Path | None:
    # 大半のアプリは .wasm を同梱するが、FigCraft のように
    # MIME 判定を避けて .wasm.bin で配布するものもある。
    for pattern in ("*.wasm", "*.wasm.bin"):
        found = _first_file(root, pattern)
        if found is not None:
            return found
    return None


def verify(out: Path, min_apps: int) -> list[str]:
    problems: list[str] = []

    index = out / "index.html"
    if not index.is_file():
        problems.append("public/index.html がありません")
        return problems
    if not (out / "404.html").is_file():
        problems.append("public/404.html がありません")

    apps_root = out / "apps"
    if not apps_root.is_dir():
        problems.append("public/apps/ がありません")
        return problems

    app_dirs = sorted(
        path for path in apps_root.iterdir() if path.is_dir() and path.name != "index"
    )
    if len(app_dirs) < min_apps:
        problems.append(
            f"アプリが {len(app_dirs)} 件しかありません(最低 {min_apps} 件必要です)"
        )

    for app_dir in app_dirs:
        slug = app_dir.name
        app_index = app_dir / "index.html"
        if not app_index.is_file():
            problems.append(f"apps/{slug}/index.html がありません")
            continue
        app_sub = app_dir / "app"
        if (
            (app_dir / "snippets").is_dir()
            and app_sub.is_dir()
            and not (app_sub / "snippets").is_dir()
        ):
            problems.append(
                f"apps/{slug}/app/snippets がありません"
                "(app/ 配下の glue がスニペットを読めず起動しません)"
            )
        if _first_wasm(app_dir) is None:
            problems.append(f"apps/{slug}/ に .wasm(.wasm.bin)がありません")
        if _first_file(app_dir, "*.js") is None:
            problems.append(f"apps/{slug}/ に JavaScript がありません")
        try:
            text = app_index.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            problems.append(f"apps/{slug}/index.html を読めません: {exc}")
            continue
        if BAD_REFERENCE_RE.search(text):
            problems.append(
                f"apps/{slug}/index.html に http://localhost か file:// が残っています"
            )

    parser = _LinkParser()
    parser.feed(index.read_text(encoding="utf-8", errors="replace"))
    app_links = [link for link in parser.links if link.startswith("./apps/")]
    if len(app_links) != len(app_dirs):
        problems.append(
            f"ルート index.html のアプリリンクが {len(app_links)} 件で、"
            f"配置済みアプリ {len(app_dirs)} 件と一致しません"
        )
    for link in app_links:
        target = (out / link).resolve()
        if not target.is_dir():
            problems.append(f"index.html のリンク先がありません: {link}")
        elif not (target / "index.html").is_file():
            problems.append(f"index.html のリンク先に index.html がありません: {link}")

    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="公開物の検査")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--min-apps", type=int, default=1)
    args = parser.parse_args(argv)

    problems = verify(args.out, args.min_apps)
    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1

    print(f"verified {args.out} ({args.min_apps}+ apps, links ok)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
