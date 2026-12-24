#!/usr/bin/env bash
# config/apps.yml に従って Release ZIP を取得し、public/ を組み立てる。
# CI(.github/workflows/deploy.yml)とローカルで同じ処理を使う。
#
# 環境変数:
#   MIN_APPS           最低アプリ数(既定 15)
#   BASE_PATH          GitHub Pages のサブパス。404.html のリンクに使う
#   MAX_ZIP_BYTES      1 ZIP の上限(既定 500 MiB)
#   MAX_EXTRACT_BYTES  1 アプリ展開後の上限(既定 1 GiB)
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MANIFEST="$ROOT/config/apps.yml"
OUT="$ROOT/public"
MIN_APPS="${MIN_APPS:-15}"
BASE_PATH="${BASE_PATH:-}"
MAX_ZIP_BYTES="${MAX_ZIP_BYTES:-524288000}"
MAX_EXTRACT_BYTES="${MAX_EXTRACT_BYTES:-1073741824}"

log() { printf '==> %s\n' "$*"; }
fail() { printf 'error: %s\n' "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || fail "curl が必要です"
command -v python3 >/dev/null 2>&1 || fail "python3 が必要です"

log "Manifest を検証: $MANIFEST"
python3 "$ROOT/scripts/manifest.py" --manifest "$MANIFEST" --min-apps "$MIN_APPS" --check \
  || fail "Manifest の検証に失敗しました"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

rm -rf "$OUT"
mkdir -p "$OUT/apps"

position=0
while IFS=$'\t' read -r name slug _description version url sha; do
  position=$((position + 1))
  log "[$position] $name v$version"

  zip="$tmp/$slug.zip"
  curl --fail --location --silent --show-error \
    --retry 3 --retry-delay 2 --retry-all-errors --max-time 900 \
    --output "$zip" "$url" \
    || fail "$name: ZIP を取得できません: $url"

  size="$(wc -c < "$zip" | tr -d ' ')"
  if [ "$size" -ge "$MAX_ZIP_BYTES" ]; then
    fail "$name: ZIP が $size バイトで上限 $MAX_ZIP_BYTES バイト以上です"
  fi

  if [ -n "$sha" ]; then
    actual="$(sha256sum "$zip" | cut -d' ' -f1)"
    if [ "$actual" != "$sha" ]; then
      fail "$name: sha256 が一致しません(期待 $sha / 実際 $actual)"
    fi
  else
    log "  sha256 未設定のためハッシュ検証を省略します"
  fi

  python3 "$ROOT/scripts/extract_app.py" \
    --zip "$zip" \
    --dest "$OUT/apps/$slug" \
    --max-bytes "$MAX_EXTRACT_BYTES" \
    || fail "$name: ZIP を展開できません"

  [ -f "$OUT/apps/$slug/index.html" ] || fail "$name: 展開後に index.html がありません"

  # PhotoCraft 0.24.6 の app/photocraft-web.js は、wasm-bindgen のスニペットを
  # 自分の位置からの相対パス(snippets/...)で読み込む。ZIP はルートにしか
  # snippets/ を持たないため、そのままだと 404 で起動が止まる。
  # ルートの snippets/ を app/ 配下にも複製して解消する。
  app_root="$OUT/apps/$slug"
  if [ -d "$app_root/snippets" ] && [ -d "$app_root/app" ] && [ ! -d "$app_root/app/snippets" ]; then
    cp -R "$app_root/snippets" "$app_root/app/snippets"
  fi
done < <(python3 "$ROOT/scripts/manifest.py" --manifest "$MANIFEST" --tsv)

log "一覧ページを生成"
python3 "$ROOT/scripts/generate-index.py" \
  --manifest "$MANIFEST" \
  --out "$OUT" \
  --base-path "$BASE_PATH" \
  || fail "一覧ページを生成できません"

: > "$OUT/.nojekyll"

log "公開物を検査"
python3 "$ROOT/scripts/verify_site.py" --out "$OUT" --min-apps "$MIN_APPS" \
  || fail "公開物の検査に失敗しました"

log "完了: $OUT"
