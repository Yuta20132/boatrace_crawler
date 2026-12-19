# boatrace_crawler

Boatrace Open API の日別 JSON と全国公式サイトの3連単オッズを取得・解析するクローラーです。原文の gzip 保存、共有 MySQL への取得履歴の登録、正規化データを公開するためのトランザクション処理を備えています。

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

DB 連携時に利用する `fetch-raw` は gzip と `source_fetches` の取得履歴を保存します。原文パスは `RAW_DATA_DIR` からの相対パスで、同日・同内容の再取得も個別の履歴に記録します。正規化前の `available_at_utc` は NULL です。接続や登録に失敗しても、保存済みの原文は残ります。未公開分は `import-raw` で取り込めます。

## DBを使わずに取得・解析する

`inspect-api` は場別にレース・枠・展示・気象・結果・払戻の件数を表示します。気象は展示時と本番を別々に数えます。`inspect-odds` は1レースの3連単の組番数、数値のある件数、締切時表示、更新日時を表示します。場番号の既定値は大村（24）です。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-api --date 2026-09-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-odds --date 2026-09-10 --stadium 24 --race 3
```

日付を省略するとJST当日を対象にし、APIは `today.json` を使用します。取得時は解析前に `RAW_DATA_DIR/{open_api,odds3t}/YYYY-MM-DD/` へ原文 gzip と取得情報（`*.meta.json`）を保存します。取得情報にはURL、UTC受信時刻、原文の相対パス、圧縮前のSHA-256が含まれます。両コマンドともDBへの書き込みはありません。

- `--print-json` を追加すると、正規化した明細を標準出力に表示します。小数は精度を保つため文字列で出力します。
- `--file` に保存済み原文のパスを指定すると通信せず再解析します。JSON・HTMLとそれぞれのgzipに対応します。過去分は開催日も指定してください。Composeではコンテナ内のパスを使います。
- オッズは6艇分の表で120通りを検証し、欠場などは元表示を残して倍率を `null` にします。対象レースが一致しない場合や表が欠けている場合はエラーで終了します。過去日の締切時オッズは締切前の観測に使用できません。

## 日別データのDB取り込み（Phase 3.4）

初期化済みのスキーマに24場を登録してから実行します。`seed-stadiums` は既存の場情報を保持します。開発用 `boatrace` の対象期間は [AGENTS.md](AGENTS.md#db変更と運用) を確認してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli seed-stadiums
docker compose run --rm -T crawler python -m boatrace_crawler.cli open-api --date 2026-12-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17
```

`open-api` は日付省略時に `today.json` を取得します。`import-raw` は通信せず、指定日（既定はJST当日）の `source_fetches` または `*.json.meta.json` に対応する原文を使います。旧 `crawler.py` が保存した取得情報のないファイルは解析専用です。

同日の取り込みはMySQLの名前付きロックで直列化します。取得履歴を先に登録し、受信時刻と取得IDの昇順で、1ファイルずつ変更のあった観測と公開時刻を確定します。払戻の訂正は結果一式を再保存します。解析・保存エラー時は後続の公開を止めます。原因を解消して同日の `import-raw` を再実行してください。後続が公開済みの場合は遅延投入を拒否します。過去日の確定版は実際に公開した時刻以降のみ利用可能です。

## 過去の一括取得（Phase 4）

既存26表の環境は先に下記の差分SQLを適用してください。JSTの前日までを両端含みで指定します。開発用のスキーマ名 `boatrace` では、DB書き込み対象を開催日2026-11-01〜2026-12-31に制限します。範囲外の日を含む指定は開始前に拒否します。

```sh
docker compose build crawler
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill --start-date 2026-12-01 --end-date 2026-12-07
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill --start-date 2026-12-17 --end-date 2026-12-17 --source results_v2
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17 --source results_v2
```

| `--source` | 取得範囲 |
|---|---|
| `auto`（backfillの既定） | 通年は年別ZIP、それ以外は当年・前年をv1、以前を日別アーカイブ |
| `open_api`（import-rawの既定） | 日別v1。全場共通の1取得 |
| `archive` | [日別アーカイブ](https://github.com/boatraceopenapi/api-archive)。2020年以降かつ当年と過去6年の先月末まで |
| `archive_zip` | 2020年から前年まで。1月1日〜12月31日の通年のみ。原文は年初のディレクトリに保存し、全メンバーを同じ取得IDで一括公開 |
| `programs_v3` / `results_v2` | 旧番組／結果の補完。結果から出走表を作成しない |

同じ範囲で再実行すると、完了済みの取得元・日（ZIPは年）をスキップします。`--force` は再取得です。保存済みの未公開原文は先に再処理し、失敗したらその対象の後続公開を止めます。独立した日を処理してから、失敗があれば非ゼロ終了します。修復後の原文は元のハッシュと一致する必要があります。取得・取り込みの成否は `collection_attempts`、実際の公開時刻は `source_fetches` で確認できます。

表示する件数は今回処理した原文の集計です。`stadium_days` は場数の日別合計、`preview_missing` は展示タイムがない枠の割合、`pending_results` は結果ブロック未掲載数、`missing_payouts` は結果があり払戻明細がないレース数です。未提供の指標は N/A です。過去版の取得日時を締切前に戻す処理はありません。

## MySQL スキーマ

MySQL 8.0.16 以降の空の専用スキーマに、DDL 権限のあるユーザーで [27 テーブルの定義](schema/boatrace.sql) を適用します。`init-db` は `crawler` と同じ接続設定を使います。対話実行で `DB_PASSWORD` が未設定の場合はパスワードを入力できます。

```sh
docker compose run --build --rm init-db boatrace.sql
docker compose run --rm crawler python -m boatrace_crawler.cli db-check
```

Phase 2 より前に初期化済みの場合は、対象スキーマで [差分 SQL](schema/migrations/001_source_fetch_raw_path.sql) を一度適用します。`source_fetches.raw_path` に 512 文字を超える値や、新しい照合順序（`utf8mb4_bin`）で重複する値がある場合は事前に解消してください。`init-db boatrace.sql` はテーブルやビューがあるスキーマへの適用を拒否します。MySQL の DDL は途中まで適用される場合があるため、初期化に失敗したらテーブル一覧で状態を確認してください。独自のテーブル定義は [例](schema/example.py) のように `metadata` に記述し、`init-db example.py` で作成できます。

Phase 3.4の26表がある場合は、バックアップ後に対象スキーマを選択し、[002_phase4.sql](schema/migrations/002_phase4.sql) を一度だけ適用します。既存行はそのままで、新列はNULL、追加表は空から始まります。新規用DDLには反映済みです。途中で止まった場合は適用済みの列・表を確認し、未適用の文だけを実行してください。

## ローカルでの確認

```sh
uv sync --locked --python 3.14
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

MySQL 統合テストには、初期化済みの専用スキーマ `boatrace_phase2_test` が必要です。そのスキーマへの接続を設定してから `BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_publication.py` で実行します。

Phase 3.4・4 の統合テストは、空の専用スキーマ `boatrace_phase34_test` を作成してから以下を実行します。DBホスト・ポートと認証情報はテスト用の接続先に合わせてください。初期化は初回のみです。

```sh
DB_NAME=boatrace_phase34_test uv run python init_db.py schema/boatrace.sql
DB_NAME=boatrace_phase34_test BOATRACE_TEST_MYSQL=1 uv run pytest
```
