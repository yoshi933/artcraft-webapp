#!/usr/bin/env python3
"""Manifest から公開サイトの入口ページを生成する。

生成物:
    <out>/index.html      アプリ一覧
    <out>/404.html        404 ページ
    <out>/apps/index.json 一覧のメタデータ

リンクは "./apps/<slug>/" の相対 URL にする。GitHub Pages の
サブパス(/<repo>/)配下でも、そのまま動作させるため。
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from manifest import ManifestError, load_manifest  # noqa: E402

STYLE = """
    :root {
      color-scheme: light dark;
      --bg: #f6f5f3;
      --fg: #1c1d21;
      --muted: #62656e;
      --card: #ffffff;
      --line: #e2e0dc;
      --accent: #3b6fe0;
    }
    @media (prefers-color-scheme: dark) {
      :root {
        --bg: #17181b;
        --fg: #ececef;
        --muted: #9a9da6;
        --card: #202126;
        --line: #2e3037;
        --accent: #7ea2ff;
      }
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--fg);
      font: 16px/1.6 system-ui, -apple-system, "Segoe UI", "Hiragino Sans",
        "Noto Sans JP", sans-serif;
    }
    main { max-width: 68rem; margin: 0 auto; padding: 4rem 1.5rem 5rem; }
    header { margin-bottom: 2.5rem; }
    h1 { margin: 0 0 0.4rem; font-size: clamp(1.9rem, 4vw, 2.6rem); letter-spacing: -0.02em; }
    header p { margin: 0; color: var(--muted); }
    ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.9rem;
      grid-template-columns: repeat(auto-fill, minmax(16rem, 1fr)); }
    .card {
      display: flex; flex-direction: column; gap: 0.35rem;
      padding: 1.1rem 1.2rem; border: 1px solid var(--line); border-radius: 12px;
      background: var(--card); color: inherit; text-decoration: none;
      transition: border-color 120ms ease, transform 120ms ease;
    }
    .card:hover, .card:focus-visible {
      border-color: var(--accent); transform: translateY(-2px); outline: none;
    }
    .top { display: flex; align-items: baseline; justify-content: space-between; gap: 0.75rem; }
    .name { font-weight: 650; }
    .ver { color: var(--muted); font-size: 0.78rem; font-variant-numeric: tabular-nums; }
    .desc { margin: 0; color: var(--muted); font-size: 0.9rem; }
    footer { margin-top: 3rem; color: var(--muted); font-size: 0.82rem; }
    .empty { color: var(--muted); }
"""


def _card(app: dict) -> str:
    slug = html.escape(app["slug"], quote=True)
    name = html.escape(app["name"])
    version = html.escape(app["version"])
    description = html.escape(app["description"])
    desc_html = f'\n          <p class="desc">{description}</p>' if description else ""
    return f"""      <li>
        <a class="card" href="./apps/{slug}/">
          <span class="top">
            <span class="name">{name}</span>
            <span class="ver">v{version}</span>
          </span>{desc_html}
        </a>
      </li>"""


def render_index(site: dict, apps: list[dict]) -> str:
    title = html.escape(site["site_title"])
    description = html.escape(site["site_description"] or site["site_title"])
    cards = "\n".join(_card(app) for app in apps)
    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <meta name="description" content="{description}">
  <link rel="icon" href="data:,">
  <style>{STYLE}  </style>
</head>
<body>
  <main>
    <header>
      <h1>{title}</h1>
      <p>{description}</p>
    </header>
    <ul>
{cards}
    </ul>
    <footer>{len(apps)} 個のアプリを配信中。各アプリは Release の ZIP から自動で配置しています。</footer>
  </main>
</body>
</html>
"""


def render_404(site: dict, base_path: str) -> str:
    title = html.escape(site["site_title"])
    root = f"/{html.escape(base_path.strip('/'))}/" if base_path.strip("/") else "/"
    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex">
  <title>ページが見つかりません — {title}</title>
  <style>{STYLE}  </style>
</head>
<body>
  <main>
    <header>
      <h1>ページが見つかりません</h1>
      <p>URL が変更されたか、アプリが公開されていない可能性があります。</p>
    </header>
    <p><a href="{root}">{title} の一覧へ戻る</a></p>
  </main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="一覧ページの生成")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--base-path", default="", help="GitHub Pages のサブパス")
    args = parser.parse_args(argv)

    try:
        site, apps = load_manifest(args.manifest)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(render_index(site, apps), encoding="utf-8")
    (out / "404.html").write_text(render_404(site, args.base_path), encoding="utf-8")

    apps_dir = out / "apps"
    apps_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "title": site["site_title"],
        "description": site["site_description"],
        "apps": [
            {
                "name": app["name"],
                "slug": app["slug"],
                "description": app["description"],
                "version": app["version"],
                "url": f"./apps/{app['slug']}/",
            }
            for app in apps
        ],
    }
    (apps_dir / "index.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"generated index.html, 404.html, apps/index.json ({len(apps)} apps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
