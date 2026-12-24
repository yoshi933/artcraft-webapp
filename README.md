# ArtCraft Web

ArtCraft の Web アプリ 15 本を 1 つの GitHub Pages サイトで配信するリポジトリです。

```text
https://yoshi933.github.io/ArtCraft-webapp/                 # アプリ一覧
https://yoshi933.github.io/ArtCraft-webapp/apps/filmcraft/  # FilmCraft
```

各アプリの本体はこのリポジトリに含めません。`config/apps.yml` に書いた GitHub Release の
ZIP を GitHub Actions が取得し、`public/apps/<slug>/` へ展開して Pages として公開します。
`public/` は毎回作り直す生成物なのでコミットしません。

## 使い方

### アプリを更新する

1. `config/apps.yml` の対象アプリの `version`、`zip_url`、`sha256` を新しい Release に合わせる
2. Pull Request を作る
3. CI が 15 アプリすべての取得・ハッシュ検証・展開・構造検査を行う
4. `main` にマージすると GitHub Pages が一括で再公開される

1 アプリだけの更新でも全アプリを取得し直します。公開物が常に完全な集合になり、
一部のアプリが消えた状態で公開される事故を防ぐためです。

### アプリを追加する

`config/apps.yml` の `apps:` に 1 ブロック追加します。`slug` が公開 URL になるので、
あとから変更しないでください。

```yaml
  - name: NewCraft
    slug: newcraft
    description: 説明文
    version: 1.0.0
    zip_url: https://github.com/storytold/newcraft/releases/download/v1.0.0/newcraft-web-1.0.0.zip
    sha256: <SHA256SUMS.txt に記載の 64 桁のハッシュ>
```

`sha256` は各 Release の `SHA256SUMS.txt` にある `*-web-<version>.zip` の行から取れます。
空欄でも動作しますが、改ざん検知のため記入を推奨します。

`zip_url` は `https://github.com/storytold/` で始まる URL しか登録できません。
別の組織から取得する場合は、`allowed_url_prefixes` に接頭辞を追加してください。

## ローカルで確認する

Python 3 と curl だけあれば、CI と同じ処理をローカルで再現できます。

```bash
MIN_APPS=1 BASE_PATH=ArtCraft-webapp bash scripts/build-site.sh
python3 -m http.server --directory public 8000
# http://localhost:8000/ を開く
```

`MIN_APPS` は最低アプリ数の検査値です。既定は 15 で、CI も 15 で実行します。
一部のアプリだけ確認したいときは `config/apps.yml` を一時的に絞ってください。

## リポジトリ構成

```text
.
├── .github/
│   ├── dependabot.yml           # Actions の SHA 固定を更新
│   └── workflows/deploy.yml     # ビルドと Pages へのデプロイ
├── config/apps.yml              # 配信するアプリの定義(正本)
├── scripts/
│   ├── build-site.sh            # 取得・検証・展開・一覧生成の入口
│   ├── manifest.py              # apps.yml の読み込みと検証
│   ├── extract_app.py           # ZIP の安全な展開
│   ├── generate-index.py        # index.html / 404.html / apps/index.json の生成
│   └── verify_site.py           # 公開前の最終検査
└── public/                      # 生成物(.gitignore 済み)
```

## 処理の流れ

`scripts/build-site.sh` は次の順で動きます。

1. `config/apps.yml` を検証する(必須項目、slug の一意性と書式、`zip_url` の接頭辞)
2. 各 ZIP を `curl` で取得する(失敗時は 3 回再試行)
3. `sha256` が設定されていれば照合する
4. ZIP の全エントリを検査してから展開する(絶対パス、`..`、シンボリックリンクを拒否)
5. ZIP 直下のディレクトリが 1 つだけなら、その階層を取り除いて `public/apps/<slug>/` へ置く
6. 一覧ページ `public/index.html`、`public/404.html`、`public/apps/index.json` を生成する
7. `public/.nojekyll` を作成する
8. 公開物を検査する

上限は 1 ZIP あたり 500 MiB、1 アプリの展開後 1 GiB です。環境変数
`MAX_ZIP_BYTES`、`MAX_EXTRACT_BYTES` で変更できます。

## 公開前の検査

`scripts/verify_site.py` が次を確認し、1 つでも失敗するとデプロイしません。

- アプリ数が 15 以上
- 各 `apps/<slug>/` に `index.html`、WebAssembly、JavaScript がある
- ルート `index.html` のリンクがすべて実在する `apps/<slug>/index.html` を指す
- `404.html` がある
- アプリの `index.html` に `http://localhost` や `file://` が残っていない

WebAssembly は `.wasm` と `.wasm.bin` の両方を認めます。FigCraft は MIME 判定を避けるため
`.wasm.bin` で配布しているためです。

PhotoCraft 0.24.6 は ZIP のルートにしか `snippets/` を持たない一方、`app/photocraft-web.js` が
スニペットを自分の位置から `snippets/...` として読み込みます。そのままだと 404 で起動が
止まるため、ビルド時にルートの `snippets/` を `app/` 配下へ複製しています。
`scripts/build-site.sh` の該当コメントを参照してください。

## GitHub Pages 固有の注意

- ZIP に含まれる `_headers` や `.htaccess` は Netlify / Cloudflare / Apache 向けの指定で、
  GitHub Pages では適用されません。ヘッダーは GitHub Pages の既定動作に従います。
- GitHub Pages は `.wasm` を `application/wasm` で配信します。SharedArrayBuffer は使わない
  構成のため COOP/COEP は設定していません。
- アプリは相対 URL でアセットを読むため、`/apps/<slug>/` 配下への配置でそのまま動きます。
- 独自ドメインを使う場合は `public/CNAME` の生成を追加してください。現在は未使用です。

## セキュリティ方針

- `zip_url` は許可した接頭辞の `https://` URL のみ。トークンなどの認証情報は URL に埋めない
- Actions の権限は `contents: read`、`pages: write`、`id-token: write` のみ
- Actions はコミット SHA に固定し、更新は Dependabot で行う
- ZIP 内の HTML や JavaScript を一覧ページ側で読み込んだり実行したりしない。配信するのは
  各 Release の成果物そのもの

## リポジトリ名の変更

現在は `yoshi933/filmcraft-web` です。`ArtCraft-webapp` へ改名する場合は
Settings → General → Repository name で変更します。Pages の URL は
`https://yoshi933.github.io/ArtCraft-webapp/` になります。公開 URL は workflow が
リポジトリ名から組み立てるため、設定ファイルの変更は不要です。

Pages の Source は GitHub Actions を選択してください(Settings → Pages)。
