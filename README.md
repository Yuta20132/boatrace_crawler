# boatrace_crawler

ボートレースの出走表・展示・気象・オッズ・結果・払戻を収集する Python 製の CLI です。Boatrace Open API の日別データに、全国公式サイトの情報や各場独自の展示タイム、選手コメントを追加できます。

取得した JSON や HTML は gzip で保存します。MySQL に取り込むと、原文を受信した時刻と、解析を終えてデータを利用できるようになった時刻が記録されます。たとえば「締切5分前にどのオッズが分かっていたか」を後から検証できます。

| やりたいこと | 最初に読むところ |
|---|---|
| 今日のレースを取得してみる | [DBなしで試す](#dbなしで試す) |
| 番組や結果を保存する | [MySQLの準備](#mysqlの準備) → [日別データを取り込む](#日別データを取り込む) |
| 過去のデータをまとめて取得する | [期間を指定する](#過去の開催日2025年など) |
| 特定の場の展示・機力評価・コメント・機材を調べる | [24場の取得手順と対応項目](document/stadiums.md) |
| オッズを収集する、定期実行を設定する | [オッズの取得](document/operations.md#全国公式オッズ) · [定期実行・監視・バックアップ](document/operations.md#定期実行監視バックアップ) |

## DBなしで試す

[uv](https://docs.astral.sh/uv/) を用意し、リポジトリのルートで実行します。Python 3.14 の環境を作り、当日（日本時間）の全開催場のデータを取得します。Docker や `.env` は不要です。

```sh
uv sync --locked --python 3.14
RAW_DATA_DIR=./data/raw uv run python -m boatrace_crawler.cli inspect-api
```

最初の行に開催日と総レース数、その下に場別の件数が出れば解析成功です。たとえば `場24` は大村、`races` はレース数、`entries` は出走枠数です。展示前は `previews`、結果発表前は `results` が 0 のこともあります。

原文と取得情報（`*.json.gz` と `*.json.meta.json`）は `data/raw/open_api/YYYY-MM-DD/` に残ります。過去の日付を調べるには `--date YYYY-MM-DD`、明細を見るには `--print-json` を追加します。[保存済みの原文を通信なしで解析する方法](document/operations.md#dbを使わずに取得解析する)もあります。

## MySQLの準備

以降は Docker Compose で実行します。[Compose 設定](docker-compose.yaml) は既存の MySQL 8.0.16 以降に接続します。MySQL サーバー、専用スキーマ、接続ユーザーはあらかじめ用意してください。

### 1. 接続先を設定する

`.env` がなければ [設定例](.env.example) をコピーし、実際の接続情報に書き換えます。認証情報を含む `.env` はコミットしないでください。

```sh
cp -n .env.example .env
```

| 設定 | 指定する値 |
|---|---|
| `DOCKER_NETWORK` | MySQL に接続できる既存の Docker ネットワーク名 |
| `DB_HOST` / `DB_PORT` | コンテナから見た接続先。例は `shared-mysql` / `3306` |
| `DB_NAME` | 作成済みの専用スキーマ名 |
| `DB_USER` / `DB_PASSWORD` | 接続ユーザーとパスワード。初期化にはテーブル作成権限が必要 |
| `HOST_DATA_DIR` | ホストの保存先。例の `./data` がコンテナの `/app/data` に対応 |
| `RAW_DATA_DIR` | コンテナ内の原文保存先。例は `/app/data/raw` |

MySQL コンテナ名が `shared-mysql` の場合、ネットワーク名は次のコマンドで確認できます。

```sh
docker inspect shared-mysql --format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}'
```

### 2. 接続とテーブルを確認する

```sh
docker compose config --quiet
docker compose --profile db-tools build
docker compose run --rm -T crawler python -m boatrace_crawler.cli db-check
```

**空の専用スキーマでのみ**、次のコマンドで[テーブル定義](schema/boatrace.sql)を適用します。既存のテーブルがある場合は初期化を省き、バックアップ後に[差分 SQL](schema/migrations/)の適用状況を確認してください。

```sh
docker compose run --rm init-db boatrace.sql
```

最後に24場の基本情報を登録します。既存の場名と登録済みの水面情報は保持されます。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli seed-stadiums
```

## 日別データを取り込む

まず1日分の番組を取り込みます。開催日は日本時間で指定します。例では 2026 年 12 月 17 日を使います。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli open-api --date 2026-12-17
```

`公開 1 件 fetch_id=[...]` と表示されたら、日別ファイル1件の取り込みが完了しています。ここでの「公開」は、解析したデータが DB 内で利用可能になったことを指します。次の SQL で取得履歴を確認できます。

```sql
SELECT id, source_kind, fetched_at_utc, available_at_utc, raw_path
FROM source_fetches
WHERE source_kind = 'open_api'
ORDER BY id DESC
LIMIT 5;
```

`fetched_at_utc` は受信時刻、`available_at_utc` は利用可能になった時刻です。どちらも UTC です。後者が `NULL` なら未公開です。保存済みの原文があれば、失敗原因を解消した後で同じ日を再処理できます。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17
```

### 番組にオッズや場別情報を追加する

大村（場番号24）の第3レースで、締切時の全7賭式のオッズと場公式の情報を取得する例です。掲載が終了した画面は取得できない場合があります。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-odds --date 2026-12-17 --stadium 24 --race 3 --mode closing --page all
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --date 2026-12-17 --stadium 24 --race 3
```

締切前の予測に使うオッズは、発売中に[予定時刻を指定して収集](document/operations.md#全国公式オッズ)します。取り逃した時点を締切時の倍率で埋めると、予測時には知り得なかった情報が混ざります。

## 過去の開催日（2025年など）

`backfill` は開始日と終了日を含め、日本時間の前日までを取得します。同じ範囲を再実行すると完了分をスキップします。まず短い期間で確認してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill --start-date 2026-12-01 --end-date 2026-12-07
```

2025年などの過去分も同じスキーマに保存します。ローカル開発用の `boatrace` では開催日を **2026-11-01〜2026-12-31** に限定し、範囲外の検証には別の専用スキーマを使ってください。これは運用上の制限です。既存の `boatrace_history` の行は自動移行されません。

[取得元の選択と再開方法](document/operations.md#過去の一括取得) · [全国公式の補完と期別成績](document/operations.md#全国公式の補完と期別成績) · [相対風向](document/operations.md#全24場の相対風向) · [潮位とコメント解析](document/operations.md#外部データとコメント解析)

## ローカルでの確認

```sh
uv sync --locked --python 3.14
uv run python -m boatrace_crawler.cli --help
uv run ruff check .
uv run ruff format --check .
uv run pytest
git diff --check
```

[MySQL 統合テスト](document/operations.md#ローカルでの確認)には専用のテストスキーマを使用します。実装は [CLI](src/boatrace_crawler/cli.py)、[解析処理](src/boatrace_crawler/parsers/)、[DB 保存処理](src/boatrace_crawler/repositories/) からたどれます。

### 大村の締切5分前予測向け補助収集

当日の番組・締切変更・結果・払戻は既存の定期ジョブで取得する。全国のオッズ取得が長引いても、大村（24）の直前情報を別プロセスで毎分確認できる。同じDB・データ領域を使い、1台のみで起動する。

```sh
docker compose up -d --build omura-preview
docker compose ps omura-preview
docker compose logs --tail 30 omura-preview
docker compose stop omura-preview
```

JST 6時から日付変更まで、最新の公開済み締切まで5分超〜16分以内のレースで、6艇分の展示タイム・ST・進入または展示時の風向・風速・水温・波高が不足する場合だけ全国公式 beforeinfo を取得する。原文と公開時刻を保存し、部分公開は次回再確認する。公式の is-wind1〜17 は新規取得から風向番号にも保存し、未知の表記はNULLのままにする。既存行は変更しない。結果時の天候や遅れて到着したデータを締切前の入力として補完しない。

ヘルスチェックは直近210秒以内の正常巡回（対象なし・夜間待機を含む）を示す。データの充足は jobs.jsonl の incomplete_preview と予測側の見送り理由も確認する。自動再起動は unless-stopped。単発実行は常駐停止中に docker compose run --rm -T omura-preview python -m boatrace_crawler.jobs.omura_preview once を使う。
