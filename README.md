# boatrace_crawler

Boatrace Open API の日別 JSON を取得するクローラーです。原文の gzip 保存、共有 MySQL への取得履歴の登録、正規化データを公開するためのトランザクション処理を備えています。

## 初回設定

Python 3.14、uv、Docker Compose を使用します。Mac と Ubuntu Server で同じ Compose コマンドを実行できます。

```sh
docker inspect shared-mysql --format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}'
cp .env.example .env
docker compose config --quiet
docker compose --profile db-tools build
```

`.env` の `DOCKER_NETWORK` に共有 MySQL のネットワーク名を設定し、`DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD` を接続先に合わせます。既定のネットワークは `yutaxxx_default`、接続先は `shared-mysql:3306/boatrace` です。Compose は `HOST_DATA_DIR` をコンテナの `/app/data` にマウントします。コンテナ内の原文保存先は `RAW_DATA_DIR` で、設定例は `/app/data/raw` です。開催日は日本時間で決まり、取得時刻と公開時刻は UTC で記録します。

```sh
docker compose run --rm crawler python -m boatrace_crawler.cli --help
docker compose run --rm crawler python -m boatrace_crawler.cli db-check
```

## 原文の取得

Phase 3 のデータ取得は Docker Compose で実行します。`crawler.py` は日付省略時に `today.json` を取得し、原文を gzip に保存します。`--print-json` で整形した JSON を標準出力に、保存先を標準エラーに出します。以下の操作に DB 接続は不要です。

```sh
docker compose build crawler
docker compose run --rm -T crawler python crawler.py --output /app/data/raw/open_api --print-json

# 日付指定で取得する場合
# docker compose run --rm -T crawler python crawler.py --date 2026-12-08 --output /app/data/raw/open_api --print-json
```

JSON をファイルとして確認する場合は、次のように実行します。`-T` は疑似端末を無効にするオプションです。`>` の出力先はホスト側に作成されます。

```sh
mkdir -p data
docker compose run --rm -T crawler python crawler.py --output /app/data/raw/open_api --print-json > data/today.json
```

`HOST_DATA_DIR=./data` の設定では、原文 gzip はホストの `data/raw/open_api/YYYY-MM-DD/` に保存されます。

DB 連携時に利用する `fetch-raw` は gzip と `source_fetches` の取得履歴を保存します。原文パスは `RAW_DATA_DIR` からの相対パスで、同日・同内容の再取得も個別の履歴に記録します。正規化前の `available_at_utc` は NULL です。接続や登録に失敗しても、保存済みの原文は残ります。日別 JSON の正規化・取り込み CLI は手順書の Phase 3 です。

## MySQL スキーマ

MySQL 8.0.16 以降の空の専用スキーマに、DDL 権限のあるユーザーで [26 テーブルの定義](schema/boatrace.sql) を適用します。`init-db` は `crawler` と同じ接続設定を使います。対話実行で `DB_PASSWORD` が未設定の場合はパスワードを入力できます。

```sh
docker compose run --build --rm init-db boatrace.sql
docker compose run --rm crawler python -m boatrace_crawler.cli db-check
```

Phase 2 より前に初期化済みの場合は、対象スキーマで [差分 SQL](schema/migrations/001_source_fetch_raw_path.sql) を一度適用します。`source_fetches.raw_path` に 512 文字を超える値や、新しい照合順序（`utf8mb4_bin`）で重複する値がある場合は事前に解消してください。`init-db boatrace.sql` はテーブルやビューがあるスキーマへの適用を拒否します。MySQL の DDL は途中まで適用される場合があるため、初期化に失敗したらテーブル一覧で状態を確認してください。独自のテーブル定義は [例](schema/example.py) のように `metadata` に記述し、`init-db example.py` で作成できます。

## ローカルでの確認

```sh
uv sync --locked --python 3.14
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

MySQL 統合テストには、初期化済みの専用スキーマ `boatrace_phase2_test` が必要です。そのスキーマへの接続を設定してから `BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_publication.py` で実行します。
