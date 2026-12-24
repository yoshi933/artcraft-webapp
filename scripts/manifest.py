#!/usr/bin/env python3
"""config/apps.yml を読み込み、検証して出力する。

PyYAML に依存しないよう、YAML のサブセットだけを解釈する。
対応する書式は次のとおり。

    key: value
    key:
      - value
    key:
      - sub: value
        sub2: value

コメント(行頭 "#" と、空白に続く "#")、シングル/ダブルクォート、
2 文字単位のインデントに対応する。

使い方:
    manifest.py --manifest config/apps.yml --check
    manifest.py --manifest config/apps.yml --tsv
    manifest.py --manifest config/apps.yml --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62})$")
VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]*$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

REQUIRED_KEYS = ("name", "slug", "version", "zip_url")
OPTIONAL_KEYS = ("description", "sha256")
ALLOWED_KEYS = set(REQUIRED_KEYS) | set(OPTIONAL_KEYS)

RESERVED_SLUGS = {"apps", "index", "api", "assets", "static"}


class ManifestError(Exception):
    pass


# --------------------------------------------------------------------------
# YAML サブセットのパーサ
# --------------------------------------------------------------------------


def _strip_comment(line: str) -> str:
    """行末コメントを取り除く。クォート内の "#" は残す。"""
    out: list[str] = []
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"":
            quote = ch
            out.append(ch)
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        body = value[1:-1]
        if value[0] == '"':
            return body.replace('\\"', '"').replace("\\\\", "\\")
        return body.replace("''", "'")
    return value


def _scalar(value: str) -> object:
    text = _unquote(value)
    if text in ("", "~", "null"):
        return None
    return text


class _Line:
    __slots__ = ("indent", "text", "number")

    def __init__(self, indent: int, text: str, number: int) -> None:
        self.indent = indent
        self.text = text
        self.number = number


def _tokenize(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise ManifestError(f"line {number}: インデントにタブは使えません")
        stripped = _strip_comment(raw)
        if not stripped.strip():
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        if indent % 2:
            raise ManifestError(f"line {number}: インデントは 2 の倍数にしてください")
        lines.append(_Line(indent, stripped.strip(), number))
    return lines


def _key_split_at(text: str) -> int:
    """'key: value' の ':' の位置を返す。見つからなければ -1。"""
    quote = ""
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in "'\"":
            quote = ch
            continue
        if ch == ":" and (i + 1 == len(text) or text[i + 1] == " "):
            return i
    return -1


def _is_mapping_item(text: str) -> bool:
    if text.startswith(("'", '"', "[")):
        return False
    if "://" in text.split(" ", 1)[0]:
        return False
    return _key_split_at(text) > 0


def _split_key(text: str, number: int) -> tuple[str, str]:
    """'key: value' を key と value に分ける。クォート内の ':' は無視する。"""
    position = _key_split_at(text)
    if position <= 0:
        raise ManifestError(f"line {number}: 'key: value' の形式ではありません: {text!r}")
    return text[:position].strip(), text[position + 1 :].strip()


def _parse_block(lines: list[_Line], index: int, indent: int) -> tuple[object, int]:
    if index >= len(lines):
        return None, index
    if lines[index].text.startswith("- "):
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_sequence(lines: list[_Line], index: int, indent: int) -> tuple[list, int]:
    items: list[object] = []
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent != indent or not line.text.startswith("- "):
            break
        body = line.text[2:].strip()
        number = line.number
        if not body:
            value, next_index = _parse_block(lines, index + 1, indent + 2)
            items.append(value)
            index = next_index
            continue
        if _is_mapping_item(body):
            key, raw = _split_key(body, number)
            mapping: dict[str, object] = {}
            if raw:
                mapping[key] = _scalar(raw)
                index += 1
            else:
                value, index = _parse_block(lines, index + 1, indent + 4)
                mapping[key] = value
            extra, index = _parse_mapping(lines, index, indent + 2, initial=mapping)
            items.append(extra)
            continue
        items.append(_scalar(body))
        index += 1
    return items, index


def _parse_mapping(
    lines: list[_Line], index: int, indent: int, initial: dict | None = None
) -> tuple[dict, int]:
    mapping: dict[str, object] = dict(initial or {})
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent != indent or line.text.startswith("- "):
            break
        key, raw = _split_key(line.text, line.number)
        if key in mapping:
            raise ManifestError(f"line {line.number}: キー {key!r} が重複しています")
        if raw:
            mapping[key] = _scalar(raw)
            index += 1
            continue
        value, next_index = _parse_block(lines, index + 1, indent + 2)
        mapping[key] = value
        index = next_index
    return mapping, index


def load_yaml(text: str) -> dict:
    lines = _tokenize(text)
    if not lines:
        raise ManifestError("Manifest が空です")
    value, index = _parse_block(lines, 0, 0)
    if index != len(lines):
        raise ManifestError(f"line {lines[index].number}: 解釈できない行があります")
    if not isinstance(value, dict):
        raise ManifestError("Manifest の最上位は mapping である必要があります")
    return value


# --------------------------------------------------------------------------
# 検証
# --------------------------------------------------------------------------


def _require_text(app: dict, key: str, label: str) -> str:
    value = app.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{label}: {key} は必須です")
    if CONTROL_RE.search(value):
        raise ManifestError(f"{label}: {key} に制御文字は使えません")
    return value.strip()


def validate(data: dict, min_apps: int = 1) -> list[dict]:
    title = data.get("site_title")
    if not isinstance(title, str) or not title.strip():
        raise ManifestError("site_title は必須です")

    prefixes = data.get("allowed_url_prefixes")
    if isinstance(prefixes, str):
        prefixes = [prefixes]
    if not prefixes or not isinstance(prefixes, list):
        raise ManifestError("allowed_url_prefixes は 1 件以上の URL 接頭辞が必要です")
    for prefix in prefixes:
        if not isinstance(prefix, str) or not prefix.startswith("https://"):
            raise ManifestError("allowed_url_prefixes は https:// で始まる必要があります")

    raw_apps = data.get("apps")
    if not isinstance(raw_apps, list) or not raw_apps:
        raise ManifestError("apps は 1 件以上のリストが必要です")

    apps: list[dict] = []
    seen_slugs: set[str] = set()
    seen_names: set[str] = set()

    for position, raw in enumerate(raw_apps, start=1):
        if not isinstance(raw, dict):
            raise ManifestError(f"apps[{position}]: mapping ではありません")
        unknown = set(raw) - ALLOWED_KEYS
        if unknown:
            raise ManifestError(
                f"apps[{position}]: 未知のキー {sorted(unknown)} があります"
            )

        name = _require_text(raw, "name", f"apps[{position}]")
        slug = _require_text(raw, "slug", f"apps[{position}] {name}")
        version = _require_text(raw, "version", f"apps[{position}] {name}")
        zip_url = _require_text(raw, "zip_url", f"apps[{position}] {name}")
        description = raw.get("description") or ""
        sha256 = raw.get("sha256") or ""

        if not isinstance(description, str):
            raise ManifestError(f"{name}: description は文字列で指定してください")
        if CONTROL_RE.search(description):
            raise ManifestError(f"{name}: description に制御文字は使えません")

        if not SLUG_RE.match(slug):
            raise ManifestError(
                f"{name}: slug {slug!r} は小文字英数字とハイフン(先頭は英数字)のみ使えます"
            )
        if slug in RESERVED_SLUGS:
            raise ManifestError(f"{name}: slug {slug!r} は予約されています")
        if slug in seen_slugs:
            raise ManifestError(f"{name}: slug {slug!r} が重複しています")
        if name in seen_names:
            raise ManifestError(f"name {name!r} が重複しています")
        if not VERSION_RE.match(version):
            raise ManifestError(f"{name}: version {version!r} に使えない文字があります")

        if not zip_url.startswith("https://"):
            raise ManifestError(f"{name}: zip_url は https:// で始まる必要があります")
        if not any(zip_url.startswith(prefix) for prefix in prefixes):
            raise ManifestError(
                f"{name}: zip_url は許可された接頭辞 {prefixes} で始まる必要があります"
            )
        if not zip_url.lower().endswith(".zip"):
            raise ManifestError(f"{name}: zip_url は .zip を指す必要があります")

        if sha256 and not isinstance(sha256, str):
            raise ManifestError(f"{name}: sha256 は文字列で指定してください")
        sha256 = sha256.strip().lower()
        if sha256 and not SHA256_RE.match(sha256):
            raise ManifestError(f"{name}: sha256 は 64 桁の 16 進数で指定してください")

        seen_slugs.add(slug)
        seen_names.add(name)
        apps.append(
            {
                "name": name,
                "slug": slug,
                "description": description.strip(),
                "version": version,
                "zip_url": zip_url,
                "sha256": sha256,
            }
        )

    if len(apps) < min_apps:
        raise ManifestError(
            f"アプリが {len(apps)} 件しかありません(最低 {min_apps} 件必要です)"
        )

    return apps


def load_manifest(path: str, min_apps: int = 1) -> tuple[dict, list[dict]]:
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise ManifestError(f"{path} を読めません: {exc}") from exc
    data = load_yaml(text)
    apps = validate(data, min_apps=min_apps)
    site = {
        "site_title": str(data["site_title"]).strip(),
        "site_description": str(data.get("site_description") or "").strip(),
        "allowed_url_prefixes": (
            [data["allowed_url_prefixes"]]
            if isinstance(data.get("allowed_url_prefixes"), str)
            else list(data["allowed_url_prefixes"])
        ),
    }
    return site, apps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="apps.yml の読み込みと検証")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--min-apps", type=int, default=1)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="検証して件数を表示")
    group.add_argument("--tsv", action="store_true", help="1 アプリ 1 行の TSV を出力")
    group.add_argument("--json", action="store_true", help="JSON を出力")
    args = parser.parse_args(argv)

    try:
        site, apps = load_manifest(args.manifest, min_apps=args.min_apps)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.check:
        print(f"ok: {len(apps)} apps, {len(site['allowed_url_prefixes'])} url prefixes")
    elif args.tsv:
        for app in apps:
            fields = [
                app["name"],
                app["slug"],
                app["description"],
                app["version"],
                app["zip_url"],
                app["sha256"],
            ]
            if any("\t" in field or "\n" in field for field in fields):
                print("error: TSV に使えない文字が含まれています", file=sys.stderr)
                return 1
            print("\t".join(fields))
    else:
        print(json.dumps({"site": site, "apps": apps}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
