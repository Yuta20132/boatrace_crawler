# boatrace_crawler 実装手順書

全国24場の日別データを取得し、原文とMySQLに保存する。予測時刻までに利用できた情報を再現しながら、[旧プロジェクト](https://github.com/Yuta20132/boatrace-fastapi)で収集していた番組、展示、結果、払戻、全7賭式のオッズ、公式期別成績を扱う。

- [DB設計書](../schema_document/boatrace_db_design.md)の01〜27・34・35は[現行DDL](../schema/boatrace.sql)に対応する。02・09〜16の追加列と35は[差分SQL](../schema/migrations/002_phase4.sql)にも反映済み。17の追加列と27は[Phase 5差分](../schema/migrations/003_phase5.sql)に反映済み。24の区分と34は[Phase 6差分](../schema/migrations/004_phase6.sql)に反映済み。列・キーの正本はDB設計書とし、実装時に新規用DDLと既存DB用の差分SQLをそろえる。
- Python 3.14、uv、Docker Compose、共有MySQLを使用する。開発はMac、定期実行はUbuntu Serverを想定する。[開発用DBの期間制限](../AGENTS.md#db変更と運用)に従い、ローカルの `boatrace` は開催日が2026-11-01〜2026-12-31のデータに限る。2025年など期間外の開催日は [READMEの専用スキーマ手順](../README.md#開発用期間外の開催日2025年など) に従い、`boatrace` 以外のスキーマへ取り込む。
- Phase 3.4までの `open-api`、`import-raw`、`seed-stadiums` は実装済み。Phase 5の `inspect-odds`、`collect-odds`、`backfill-odds` は全7賭式に対応。Phase 4の `backfill` と `import-raw --source` は[README](../README.md)を参照。Phase 6の `collect-official` と `collect-period` は実装済み。Phase 7.1〜7.3の大村は `collect-stadium` と `backfill-stadium` に対応。Phase 7.4は大村の一斉交換を `collect-equipment` で取得する。他場の独自データ収集はPhase 10で扱う。現状は `python -m boatrace_crawler.cli --help` で確認する。

## 旧版の取得範囲と移行先

照合元は旧版の [収集CLI](https://github.com/Yuta20132/boatrace-fastapi/blob/0293661ce5551f49b970b115e4442e02da2eefcd/app/cli_commands/collection.py)、[パーサー](https://github.com/Yuta20132/boatrace-fastapi/tree/0293661ce5551f49b970b115e4442e02da2eefcd/app/parsers)、[個別スクリプト](https://github.com/Yuta20132/boatrace-fastapi/tree/0293661ce5551f49b970b115e4442e02da2eefcd/app/scripts)。旧版の実装を照合用に使い、保存は現行の取得ID・観測履歴を使う。

| 旧版の経路 | 実装先と取得単位 | DB設計書の保存先 |
|---|---|---|
| sync-venues、backfill-api | Phase 3・4。24場の定義、v1の全場日別JSON | 01〜03、07〜16 |
| backfill-programs、download_programs.py、import_result.py | Phase 4。旧番組v3・結果v2を日別に解析 | 01、03、07〜10、12、14〜16 |
| collect-race / collect-day / backfill | Phase 6。racelistを1R・日・期間で収集 | 04、07〜10、13、34 |
| collect-detail / collect-details-day / backfill-details / refresh-unclassified-results | Phase 6。直前と結果を個別再取得。状態未判定のレースも再検査 | 11〜16 |
| collect-odds / collect-odds-day / backfill-odds / backfill-trifecta-odds | Phase 5。全国公式5画面と3連単単独、締切時・発売中を区別 | 17、18、27 |
| 取得ログ、原文キャッシュ、若松の一括収集 | Phase 4・9。原文単位で追跡し、対象場のAPIと公式オッズを組み合わせる | 01、35と各観測表 |

## 進め方

| Phase | 作業 | 優先度 | 工数の目安 |
|---|---|:---:|---:|
| 1 | PythonパッケージとDocker構成の整理 | S | 半日 |
| 2 | DB接続と共通処理 | S | 半日〜1日 |
| 3 | Open APIから1日分を取得して保存 | S | 2〜3日 |
| 4 | 日別・旧APIの一括取得と再開 | S | 要再見積り |
| 5 | 全7賭式の締切時オッズと締切前の観測 | S | 要再見積り |
| 6 | 全国公式の補完・公式期別成績 | A | 実装済み |
| 7 | 大村の独自展示・機力評価・コメント・機材交換 | S | 実装済み |
| 8 | 潮位・コメント解析 | B | 2〜3日 |
| 9 | 定期実行・監視・バックアップ | S | 1〜2日 |
| 10 | 他場への独自データ収集の展開 | 未定 | 要再見積り |

工数は実装作業の概算。過去データの取得待ちや開催日の検証で日数が増える場合がある。Phase 9のうち日次収集はPhase 3の完了時点、オッズはPhase 5の完了時点から動かす。

```mermaid
flowchart TD
    A["1 構成整理"] --> B["2 DB接続・共通処理"]
    B --> C["3 日別APIの保存"]
    C --> D["4 過去データ"]
    D --> E["5 全7賭式のオッズ"]
    D --> F["6 全国公式情報・公式期別成績"]
    F --> G["7 大村の独自情報"]
    G --> H["8 潮位・コメント解析"]
    C --> I["9 定期実行・監視"]
    E --> I
    H --> I
    D --> J["学習用データの検証"]
    I --> J
    I --> K["10 他場への展開"]
```

## Phase 1　プロジェクト構成の整理

### 1.1 現行の取得処理を確認する

```bash
docker compose build crawler
docker compose run --rm crawler python crawler.py --date 2026-12-01
ls -lh data/raw/open_api/2026-12-01/
```

生成した gzip ファイルを移行前後の比較に使う。既存の `--date` と `--output`、日付省略時に日本時間の当日を使う動作を維持する。

### 1.2 モジュールを分割する

| パス | 責務と主なファイル |
|---|---|
| `docker-compose.yaml`、`Dockerfile` | crawler・init-dbの実行環境 |
| `pyproject.toml`、`uv.lock` | 依存関係とバージョンの固定 |
| `.env.example`、`.env` | 設定例と各環境の実値。実値はGit管理から除外 |
| `schema/boatrace.sql`、`init_db.py` | 新規DBの初期化 |
| `src/boatrace_crawler/` | __init__.py、cli.py、config.py、database.py |
| `clients/` | base.py、open_api.py、official.py。通信・再試行 |
| `parsers/open_api/` | program.py、preview.py、result.py。JSONを正規化 |
| `parsers/official/` | odds.py、condition.py、inspection.py。全国公式HTMLを解析 |
| `parsers/stadiums/` | base.py、omura.py、gamagori.py。場ごとの差分を扱う |
| `repositories/` | source_fetch.py、race.py、entry.py、preview.py、result.py、odds.py。DB入出力 |
| `services/` | import_open_api.py、collect_odds.py、collect_exhibitions.py。処理全体を制御 |
| `storage/raw_storage.py` | gzip保存、SHA-256、原文の再読み込み |
| `jobs/` | daily.py、realtime.py、backfill.py。実行対象の選定 |
| `tests/` | fixtures、parsers、repositories。保存済みの入力例とテスト |
| `data/raw/` | 取得元・開催日ごとに原文を格納 |

clientsからjobsまでは `src/boatrace_crawler/` 配下。既存の `crawler.py` は新しい処理を呼び出す入口として残す。setuptoolsのパッケージ探索にsrc配下を含め、Dockerfileと.dockerignoreも更新する。

### 1.3 依存関係を追加する

```bash
uv add httpx pydantic pydantic-settings tenacity typer
uv add beautifulsoup4 lxml
uv add --dev pytest pytest-cov ruff
```

SQLAlchemyとPyMySQLは既存定義を利用する。Dockerのcrawlerステージでもuv.lockに従って依存関係と自作パッケージをインストールし、コンテナから `python -m boatrace_crawler.cli --help` を実行できるようにする。

## Phase 2　DB接続と共通処理

### 2.1 共有MySQLに接続する

MacとミニPCのそれぞれで接続先コンテナのネットワーク名を確認する。

```bash
docker inspect shared-mysql --format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}'
```

以下はMacで確認したネットワーク名を使った設定例。ユーザー名・パスワードは対象DBの実値に変更する。

```dotenv
DB_HOST=shared-mysql
DB_PORT=3306
DB_NAME=boatrace
DB_USER=boatrace_user
DB_PASSWORD=replace_me
DOCKER_NETWORK=yutaxxx_default
HOST_DATA_DIR=./data
RAW_DATA_DIR=/app/data/raw
TZ=Asia/Tokyo
```

`docker-compose.yaml` の構成例。既存のinit-dbにも同じネットワークとDB接続設定を渡す。init_db.pyの既定値や環境変数名を合わせる。

```yaml
services:
  crawler:
    build: .
    env_file: [.env]
    volumes:
      - ${HOST_DATA_DIR:-./data}:/app/data
    networks: [shared]

  init-db:
    profiles: [db-tools]
    build:
      context: .
      target: db-tools
    working_dir: /schema
    entrypoint: ["python", "/app/init_db.py"]
    env_file: [.env]
    volumes:
      - ./schema:/schema:ro
    networks: [shared]

networks:
  shared:
    external: true
    name: ${DOCKER_NETWORK}
```

空の専用スキーマに初めて27テーブルを作る場合のみ、DDL権限のあるユーザーで実行する。作成済みの場合は接続とテーブル一覧の確認へ進む。

```bash
docker compose run --build --rm init-db boatrace.sql
```

### 2.2 取得、解析、公開の境界を決める

```mermaid
flowchart TD
    A["HTTP取得"] --> B{"成功したか"}
    B -->|失敗| C["再試行または失敗記録"]
    B -->|成功| D["原文をgzip保存"]
    D --> E["source_fetchesに登録"]
    E --> F["解析・検証"]
    F -->|正常| G["トランザクションで各表へ保存"]
    F -->|異常| H["原文と失敗記録を保持"]
    G -->|成功| I["利用可能時刻を設定してコミット"]
    G -->|失敗| J["ロールバック"]
    J --> H
```

1. config.pyで設定を検証し、database.pyでSQLAlchemyのEngineとSessionを管理する。
2. HTTPの接続・読み取りにタイムアウトを設ける。429・一時的な5xx・通信失敗は回数を制限して再試行し、Retry-Afterを尊重する。
3. 応答本文から圧縮前のSHA-256を生成し、一時ファイルへの書き込み後にリネームする。取得時刻はUTC、開催日はJSTで管理する。
4. 原文1件に対してsource_fetchesを1行作成する。解析前にこの行を確定し、失敗時はavailable_at_utcをNULLのまま残す。HTTP失敗で本文を保存できない場合は実行ログに残す。
5. 正規化した行の保存とavailable_at_utcの設定を同じトランザクションで確定する。同じ原文ファイルの再処理は元のfetch_idを使う。二重実行を防ぐため、保存先の相対パスを一意に識別できる制約または取込台帳を用意する。

## Phase 3　Open API の当日データを解析し、検証後に保存する

共有 MySQL の `boatrace.stadiums` には場番号1〜24と場名を登録済み。別の空スキーマで検証するときは、スキーマ作成後に `seed-stadiums` を実行する。Phase 3 の前半は、当日の原文取得、パーサー、オフラインでの照合まで進める。DB 連携はパーサーの完了条件を満たした後に着手する。

[当日の JSON](https://boatraceopenapi.github.io/api/v1/today.json)・[v1 スキーマ](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/schema.md)・[コード表](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md)

### 3.1 当日の原文を保存する（DB 接続不要）

リポジトリ直下から Docker Compose を使って実行する。`crawler.py` に日付を渡さず実行すると `today.json` を取得する。受信した JSON は元のバイト列のまま gzip に保存する。ディレクトリは実行時の JST 日付、ファイル名は応答の取得時刻を UTC で表す。`--output /app/data/raw/open_api` はコンテナ内の保存先で、`HOST_DATA_DIR=./data` ならホストの `data/raw/open_api/` に対応する。

```bash
docker compose build crawler
docker compose run --rm -T crawler python crawler.py --output /app/data/raw/open_api --print-json

# 日付指定で取得する場合の URL
# https://boatraceopenapi.github.io/api/v1/{YYYY}/{YYYYMMDD}.json
# docker compose run --rm -T crawler python crawler.py --date 2026-12-01 --output /app/data/raw/open_api --print-json
```

`--print-json` を付けると、取得した JSON 全体を日本語が読める形に整形して標準出力に表示する。原文 gzip の保存先は標準エラーに表示する。確認用 JSON をファイルに出力する場合は `-T` で疑似端末を無効にし、ホスト側の標準出力をリダイレクトする。

```bash
mkdir -p data
docker compose run --rm -T crawler python crawler.py --output /app/data/raw/open_api --print-json > data/today.json
```

2026-12-17 の初回取得では、展開した JSON に13場・156レース・936枠があり、レースの `date` はすべて `2026-12-17` だった。展示と結果のオブジェクトが存在していても、各艇の展示 ST と本番 ST は全件未掲載だった。今後は展示が出た時点と結果が出た時点でも同じコマンドを実行し、同一レースで差分を確認できる原文を残す。

- gzip を展開し、`programs.stadiums` と各場の `races` がオブジェクトであることを確認する。
- 場別のレース数、枠数、本文の開催日を集計する。毎回の件数は開催状況に応じて変わる。
- 取得 URL、UTC の取得時刻、保存パス、展開した本文の SHA-256 を、後で DB 取り込みに使う標本ごとに記録する。最初の取得コマンドはこれらをそろえた台帳を作らないため、素性を確認できないファイルは解析用の標本として扱う。
- 日付は保存先と本文を照合する。JST の日付境界などで食い違う原文も調査用に保持し、取り込み時に検出する。
- 保存した全量データは Git 管理外に置く。テストには必要なレースと項目だけを切り出した小さな fixture を使う。

**完了条件**　DB なしで取得から gzip 展開まで動き、本文の日付・場・レース・枠の件数を確認できる。

### 3.2 出走表を型付きのデータに変換する

1. `parsers/open_api/` に日別データの読み出しと出走表の変換を置く。サービス層からは展開した本文と対象日を渡し、パーサーは型付きのレース一覧を返す。
2. `programs.stadiums[S].races[N]` をたどる。文字列キーの場番号・レース番号・枠番を整数にし、範囲（場1〜24、レース1〜12、枠1〜6）と本文にある対応項目を照合する。構造が壊れた場合は対象日・場・レース・項目が分かるエラーにする。
3. (開催日、場番号、レース番号) をレースのキー、枠番をレース内の艇キー、登録番号を選手のキーとする。レースの締切・グレード・名称と、艇別の級別・平均 ST・勝率・モーター番号などを [SQL 定義](../schema/boatrace.sql) の型と単位にそろえる。締切は JST として読み、UTC に変換する。
4. 未掲載は `None`、実際の数値 0 は 0 として扱う。中止・順延の原表記を残す。開催節や機材世代が未確定の場合は、番号を保持し、対応する ID は `None` とする。

**完了条件**　小さな fixture で型・変換値・エラーをテストし、実データの場別レース数、枠数、締切時刻を原文と照合できる。

### 3.3 展示・気象・結果・払戻を段階的に追加する

| 工程 | 実装 | 確認する例 |
|---|---|---|
| 展示 | `preview.racers` を枠番で結合し、展示進入・展示 ST・展示タイムなどを変換する | 1号艇が展示2コースでも枠は1。負の ST、未掲載、交換部品の空配列を区別する |
| 気象 | `preview` と `result` の気象をそれぞれ変換し、どちらの観測かを保持する | 無風などの 0 を保持し、全項目が未掲載のブロックから観測を生成しない |
| 結果 | `result` から決まり手・備考・返還艇、枠別の実進入・本番 ST・着順コード・原表記を変換する | 実進入が展示進入と異なる艇、欠場、フライング、着順コード7以上、中止・順延 |
| 払戻 | 賭式別の全要素を配列の順番で保持し、組番・金額・ラベルを変換する | 同着で同一賭式に複数件ある場合、金額が未掲載の不成立、返還、払戻だけの訂正 |

未公開の判定には、ブロック内の観測値と明示された状態を使う。たとえば全艇の着順や本番 ST が未掲載で、決まり手・払戻・状態を示す値もない場合は結果を生成しない。一方、金額が `null` でも不成立ラベルがあれば保持する。判定条件を実データと fixture の両方で確認する。

**完了条件**　展示前 → 展示後 → 結果確定後の入力で、各段階で利用できるデータをオフラインで再現できる。この時点で、場別件数・代表値・欠損の扱いが確認できたら DB 連携に進む。

### 3.4 DB 取り込みを専用スキーマで検証する

| 順 | 対象 | 保存方法 |
|---:|---|---|
| 1 | `stadiums` | 初期登録された24場を参照する |
| 2 | `source_fetches` | 取得単位で1行。登録済みの原文を再処理するときは元の `fetch_id` を使う |
| 3 | `racers`、`races`、`race_entries` | 固定キーで照合・登録する。選手マスタへの過去の氏名や欠損による上書きを防ぐ |
| 4 | `race_programs`、`entry_programs`、`entry_previews`、`race_weather` | 取得 ID・時刻を除いた正規化値を直前の観測と比較し、変わった単位を追記する |
| 5 | `race_results`、`entry_results`、`payouts` | 結果一式を比較し、払戻だけが変わった場合も、親と全明細を同じ `fetch_id` で保存する |

1. `import-raw` から既存の `read_raw` と `publish_fetch` を呼ぶ。取得履歴を先に確定し、観測行と `available_at_utc` は1ファイル単位の同じトランザクションで確定する。解析・保存に失敗したら原文と未公開の履歴を残す。
2. 同日分は `fetched_at_utc, fetch_id` の昇順で直列に取り込む。途中で失敗した場合は後続の公開を止める。すでに後続が公開された日への遅延投入は、変更履歴を崩さない扱いが決まるまで専用の手順に回す。
3. 既定の `open-api` を `today.json` の取得から同じ取り込みサービスへつなぐ。専用 MySQL スキーマで確認を終えた段階で、共有データへの投入に進む。

```bash
docker compose run --rm -T crawler python -m boatrace_crawler.cli open-api --date 2026-12-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17
```

- [ ] 原文に対応する場別レース数・枠数と、各観測表の代表値を照合できる。
- [ ] 同じ原文を2回処理しても行数と公開時刻が変わらない。同じ内容を別の時刻に取得した場合は取得履歴だけが増える。
- [ ] 保存途中の例外で部分公開が起きず、同じ原文から再開できる。
- [ ] `available_at_utc <= 予測時刻` で絞り、観測単位ごとに `fetched_at_utc DESC, fetch_id DESC` で選ぶと、展示前・展示後・結果確定後の見え方を再現できる。事前予測から本番気象・本番 ST・結果・払戻を除外する。

検証用 SQL で原文とレース数・枠数を照合する。

```sql
SELECT r.race_date, r.stadium_number, COUNT(DISTINCT r.id) AS races_count,
       COUNT(e.entry_number) AS entries_count
FROM races AS r
LEFT JOIN race_entries AS e ON e.race_id = r.id
WHERE r.race_date = '2026-12-17'
GROUP BY r.race_date, r.stadium_number
ORDER BY r.stadium_number;
```

## Phase 4　過去データの一括取得

1. `--source auto` は暦年全体を含む場合に年別ZIPを選ぶ。残りの日は対象年を配信元の対応期間と照合する。2026年時点の例では2025〜2026年を通常API、2022〜2024年を[アーカイブ](https://github.com/boatraceopenapi/api-archive)から取得する。
2. 1日、7日、1か月、1年、5年の順に増やす。長期分は年別ZIPから日ごとに取り出し、Phase 3と同じ解析・保存処理に渡す。
3. 日ごとに処理済み・失敗・未取得を記録する。再開時は正常完了分をスキップし、失敗日を再試行できるようにする。
4. 開催数、艇数、展示の欠損率、結果未確定数、払戻欠損を集計する。後日取得した最終版は取得当時の締切前データと区別して評価する。

```bash
docker compose run --rm crawler python -m boatrace_crawler.cli backfill \
  --start-date 2026-12-01 --end-date 2026-12-07
```

### 4.1 取得元を増やす前に履歴を分離する

1. [DB設計書の追加案](../schema_document/boatrace_db_design.md#既存表の追加案と取得元の分離)のうち02、09〜16、35から実装する。専用MySQLで新規作成と既存26表からの移行を検証する。取得・解析・公開の試行を `collection_attempts` に残し、HTTP失敗時は取得IDを捏造しない。
2. `repositories/daily.py` の直前版比較と予測時点の検索に取得元を追加する。公開可能時刻で絞ってから取得元別に最新版を選び、設計書の優先順位を適用する。結果、払戻、走破タイム、人気、本番気象、事後発表からの補完値は当該レースの事前入力に含めない。
3. `import-raw` に取得元を指定できるようにする。取得元に応じてURL・メタデータ・本文ハッシュ・ページ識別子を検証して対応パーサーに渡す。日別応答は対象場を絞っても1回で全場を保存・公開し、場ごとの取得履歴を作らない。1つのZIPは1取得として明細の日付・メンバー名を追跡し、同じ取得IDの一部だけを先に公開しない。
4. 再開判定は対象日・取得元・対象場・R・画面・予定枠に応じて行う。同一取得元の同一対象は受信順に直列化し、未処理の失敗を飛び越えて公開しない。独立した別レース・別画面は続行し、終了時に失敗を集計して非ゼロを返す。未開催、欠測、通信失敗を区別する。

### 4.2 旧日別APIと保存済みファイル

優先経路はv1とそのアーカイブ。旧版が使用した次のURLは実装時に対象年の提供状況を確認する。配信終了時も由来が確認できる保存済み原文を再処理できるようにする。取得時刻を証明できない旧ファイルは解析・比較専用とする。

| 取得元 | 旧URLと解析対象 | 変換 |
|---|---|---|
| programs_v3 | `https://boatraceopenapi.github.io/programs/v3/YYYY/YYYYMMDD.json` の `programs[]`、`boats[]` | stadium_number・number・racer_boat_numberで照合。closed_at、title、subtitle、grade_label、距離、選手・級別・年齢・体重・平均ST・全国当地成績・機材番号と率を09・10へ |
| results_v2 | `https://boatraceopenapi.github.io/results/v2/YYYY/YYYYMMDD.json` の `results[]`、`boats[]`（旧標本の `race_results[]` も受理） | 場・Rとracer_boat_numberまたはboat_number、登録番号、実進入、着順、ST、本番気象、賭式ごとの組番・金額を12・14〜16へ |

v3の `racer_assigned_boat_number` は機材番号。2026-12-17の936枠で `racer_{national,local}_top_1_percent` は全国・当地ともv1の勝率と一致したため勝率（点）へ入れる。1着率（%）は未確認のためNULL。v2の `refunds` も返還艇と払戻配列を構造で区別する。値0を欠損として別名の項目に置き換えない。結果だけで当時の出走選手を復元しない。

**完了条件**　同じ開催日のv1、旧API、公式HTML（実ページの取得はPhase 6）を順序を変えて投入し、固定キーが増えず、各取得元の変更のみ追記される。1場だけの欠損補完と失敗日の再開、同一原文の再処理、締切後に受信した過去版の除外を確認する。

## Phase 5　全7賭式のオッズ収集

### 5.1 締切前の3連単

大村（場番号24）の締切10分前、5分前、1分前から始める。保存先はodds_snapshotsとtrifecta_odds。[全国公式3連単オッズの例](https://boatrace.jp/owpc/pc/race/odds3t?hd=20260910&jcd=24&rno=3)

| 予定時点 | 用途 |
|---|---|
| 30分前・15分前 | 初期の人気変化を確認する拡張候補 |
| 10分前 | 最初の比較用観測 |
| 5分前 | 予測時点で利用できる倍率の確認 |
| 2分前 | 直前変動を細かく見る拡張候補 |
| 1分前 | 最後の締切前観測 |
| 締切後 | 締切時表示を検証用に記録 |

```mermaid
flowchart TD
    A["毎分起動"] --> B["最新の締切から対象を抽出"]
    B --> C{"予定枠を取得済みか"}
    C -->|はい| D["スキップ"]
    C -->|いいえ| E["対象レースのページ取得"]
    E --> F["組番と倍率を解析"]
    F --> G["親と明細を一括保存"]
```

- 取得予定時刻・実際の取得時刻・ページの更新時刻は区別する。DB設計書17に従い、race_id・page_kind・scheduled_at_utcの組に一意制約を付ける。失敗時や締切変更時の再判定も行う。
- 取得に遅れた場合は実際の時刻で保存し、取り逃した過去の倍率を現在の値で補完しない。締切時表示のフラグを記録する。
- 6艇全組発売なら1回120通り。3時点で親3行・明細360行を確認する。欠場・発売停止の表示も原文で残す。
- 締切5分前に開始した取得が予測時刻に間に合わなければ、それ以前に利用可能だった観測を使う。

### 5.2 全国24場・締切時の全7賭式

1. 既存の `inspect-odds` と共通のHTTP・保存処理で `/owpc/pc/race/{画面}?hd=YYYYMMDD&jcd=SS&rno=N` を取得する。選択中の日・場・Rと賭式見出しを照合し、表のrowspan・colspanを展開する。別Rへのリンクの存在だけで受理しない。
2. `odds3t` は3連単、`odds3f` は3連複、`odds2tf` は2連単と2連複、`oddsk` は拡連複、`oddstf` は単勝と複勝。同一画面の2表は1取得で解析し、DB設計書17・18・27の規則で保存する。幅のある倍率は上下限を保持し、欠場・発売停止・空欄は数値0にしない。
3. 締切時の取得は「締切時オッズ」表示を確認する。発売中・判別不能の取得を締切時として完了扱いしない。締切前の観測は締切表示・予定時刻・受信・公開を別々に検査する。締切変更時は未取得の将来枠だけを再計算する。
4. CLI `collect-odds --date 2026-12-17 --stadium 24 --race 3 --mode closing --page all` で1R、R省略で開催日全R、`backfill-odds` で期間を指定する。`--page odds3t` は3連単だけを取得する。既定は公開済み画面を再利用し、再取得指定時は別履歴を残す。若松など場指定の一括収集はPhase 4の結果・払戻と同じレースキーで結合する。

**完了条件**　6艇全組発売の1Rで5画面・親5行、3連単120行、残り6賭式は20＋30＋15＋15＋6＋6＝92行、計212組。欠場時は掲載組番と発売状態で検査する。順序あり・なし、幅表示、同倍率の別時点、片方の表の解析失敗、1画面だけの復旧、同一原文の再処理をテストする。

## Phase 6　全国公式サイトの補完と公式期別成績

### 6.1 全国公式HTMLからの直接取得

CLI `collect-official --date 2026-12-17 --stadium 24 --race 3 --page all` を入口に、単一ページ、開催日全R、期間指定、結果未判定分のみの再取得に対応する。Phase 5と同じ日・場・Rの検証を行う。APIがない場合もracelistから固定キーを作れるようにする。

| ページ | 表示欄・解析内容 | 保存先 |
|---|---|---|
| racelist | 開催名、グレード、開催日タブ、夜間開催表示、レース名、距離、締切、進入固定、枠、登録番号、氏名、支部・出身地、級別、年齢、体重、平均ST、全国・当地・モーター・ボートの成績と番号 | 03・04、07〜10、13、34 |
| beforeinfo | 枠別の進入・展示ST・展示タイム・調整体重・チルト・プロペラ・交換部品と個数、展示気象、特殊条件 | 11〜13 |
| raceresult | 決まり手、着順・事故、登録番号、実進入、本番ST、走破タイム、本番気象、全7賭式の払戻・人気順位、返還・不成立・中止 | 12、14〜16 |

- 開催日タブの欠落時は当日を節初日と仮定しない。公式日程と照合後に04・34を登録し、07へ関連付ける。夜間開催の公式表示と旧版の推定を区別する。風向画像の番号は場別に照合し、原表示と変換根拠を保持する。
- 展示・本番とも進入順を枠番に変換する。走破タイムは分・秒・小数を検証し、事故表記を保持する。払戻の複数行と人気を同一行で対応付ける。人気だけの訂正でも公式結果一式の新版を保存する。
- 各ページの情報は固有の取得IDで保存し、v1で同じ値が得られる場合も出典を区別する。APIの空欄、締切変更、欠場、同着、順延、別日への遷移、表示なし、選手交代、払戻の訂正をfixtureで検証する。

### 6.2 日程・特殊条件・公式期別資料

| 順 | 取得対象 | 保存先 | 取得ページ・ファイル |
|---:|---|---|---|
| 1 | 開催節・期間 | meetings | [全国公式の開催日程](https://www.boatrace.jp/owpc/pc/site/index.html) |
| 2 | 前検タイム・抽選機材 | pre_inspections | [rankingmotor](https://boatrace.jp/owpc/pc/race/rankingmotor?hd=20261009&jcd=24) |
| 3 | 進入固定・安定板・周回短縮 | race_conditions | [beforeinfo](https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20251214&jcd=24&rno=7) |
| 4 | 欠場・帰郷の対象確認 | race_conditions | [information](https://boatrace.jp/owpc/pc/race/information?hd=20251220&jcd=12) |
| 5 | 得点率・順位・減点 | meeting_standings | [pointrank](https://www.boatrace.jp/owpc/pc/race/pointrank?hd=20261216&jcd=24) |
| 6 | プロフィール・期別成績 | racers、racer_period_stats | [公式ダウンロード](https://www.boatrace.jp/owpc/pc/extra/data/download.html)・[固定長レイアウト](https://www.boatrace.jp/owpc/pc/extra/data/layout.html) |

URL中のhdは開催日、jcdは2桁の場番号、rnoはレース番号。ページの表示日・場・R番号も照合する。前検は節単位で収集し、選手登録番号で結合する。期別成績の勝率は100、複勝率は10で割って格納する。

### 6.3 旧版との照合と完了判定

- 旧版と新版に同じ小さなJSON・HTMLを入力し、開催日・場・R・枠・登録番号、賭式と組番、選手成績の区分キーで突き合わせる。全7賭式の払戻とオッズは別々に確認する。件数だけでなく原表記、単位、範囲値、負のST、0・欠損・空配列を照合する。
- 旧版との差を、項目欠落、変換誤り、出典の違い、意図した変更に分類する。締切時刻と実受信時刻の分離や結果側の選手情報を番組に逆流させない処理は、変更理由と期待値をテストに残す。
- 取得経路ごとに新規作成・移行済みの専用スキーマで同一原文の再実行、解析失敗、保存途中のロールバック、再開、公開前後の検索を確認する。提供終了などで実取得できない経路は保存原文の検証と分けて報告する。

## Phase 7　大村の独自データの収集

Phase 7は大村（24）に限定し、[大村予想サイト](https://omurakyotei.jp/yosou/)と[全選手コメント](https://www.omurakyotei.jp/yosou/comment.php)を利用する。

| 入力 | 保存先 | 解析時の注意 |
|---|---|---|
| 一周・まわり足・直線・展示評価・S/D | original_exhibitions | 表示順ではなく艇番で照合。評価の満点も保存 |
| モーター総合・出足・伸足・回足 | entry_motor_ratings | 画像・記号は凡例を確認し原表記を保持 |
| 選手コメント | racer_comments | 発言時点・公開時刻・レース後の追記を区別 |
| 交換告知・使用開始日 | motors、boats | 場・機材番号・使用期間で世代を識別 |

大村の過去ページと開催中ページで解析を確認する。未掲載・未計測・解析失敗をログで区別する。

HTMLはBeautifulSoupとlxmlで解析する。動的描画が必要なページにPlaywrightを導入する。各サイトの利用条件とアクセス間隔を確認し、同じページを複数の解析処理で共有する。

### Phase 7.4　大村のモーター・ボート一斉交換

[開催初日の展望](https://omurakyotei.jp/tenbou_d.php?date=20260524)の交換告知と、[モーター成績表](https://omurakyotei.jp/data/motor.php)・[ボート成績表](https://omurakyotei.jp/data/boat.php)の通算開始日を照合する。機番ごとの算出期間は使用期間に転用しない。[実行例と差分SQL](../README.md#大村の機材交換phase-74)を参照。

## Phase 8　外部データとコメント解析

| 入力 | 保存先 | 実装条件 |
|---|---|---|
| 気象庁の天文潮位・実測潮位 | tide_observations | 場と観測地点の対応、基準面、対象時刻、予測値と実測値を区別 |
| 各場の公式水面資料 | stadiums | 水質・潮汐の影響・コース方位を出典付きで登録 |
| racer_commentsの発言本文 | racer_comment_analyses | モデル版、指示のハッシュ、解析完了時刻、評価対象の発言IDを記録 |

予測用の入力に含める条件は、原文と解析結果の両方が予測時刻までに利用できたこと。対象レースの結果・本番ST・本番気象・払戻は学習ラベルや検証に使用する。

## Phase 9　ミニPCでの自動実行・監視

```mermaid
flowchart TD
    subgraph host["Dell OptiPlex 7070・Ubuntu Server"]
        A["systemd timer"] --> B["Docker Compose・crawler"]
        B --> C[("shared-mysql")]
        C --> D["NVMe・MySQLデータ"]
        B --> E["HDD・/data/boatrace/raw"]
        C --> F["HDD・DBバックアップ"]
    end
    G["Open API"] --> B
    H["全国公式・各場サイト"] --> B
```

保存先は配置案。ミニPCではHDDのマウントを確認し、`HOST_DATA_DIR=/data/boatrace` とする。共有MySQLの保存先は既存コンテナのマウントを確認する。

| 日本時間 | 実行する処理 |
|---|---|
| 01:00 | 前日結果の再取得と補完 |
| 02:00 | 前日の欠損・重複チェック |
| 03:00 | DBバックアップ |
| 05:00 | 当日出走表・開催情報 |
| 05:30 | 前検情報・公開済みコメント |
| 06:00〜23:59の10分ごと | 日別Open APIの取得・差分保存 |
| 06:00〜23:59の毎分 | DBからオッズ・展示の取得対象を選定 |
| 各レースの展示後 | 独自展示・直前情報。未公開時は締切まで再確認 |
| 各レースの締切後 | 公式5画面の締切時オッズ、確定結果・払戻を確認。未公開分のみ再試行 |
| 月1回 | 選手マスタと期別ファイルの更新確認 |

- systemdの作業ディレクトリはリポジトリ直下とし、非対話実行ではComposeのrunに `-T` を指定する。
- 同じジョブの多重起動を防ぎ、実行日・対象場・R番号・取得件数・登録件数・所要時間・終了状態を記録する。
- 再起動後は取得可能な日別データから再開する。取り逃した締切前オッズは欠測として集計する。
- 失敗の連続、当日データの更新停止、空き容量を監視する。バックアップは別の検証用DBへの復元で確認する。

## Phase 10　他場への独自データ収集の展開

1場ごとにブランチを切る。[津（09）](../README.md#津の独自展示機力評価コメント機材交換phase-10)、[蒲郡（07）](../README.md#蒲郡の独自展示機力評価コメント機材交換phase-10)、[芦屋（21）](../README.md#芦屋の独自展示機力評価コメント機材交換phase-10)、[若松（20）](../README.md#若松の独自展示機力評価コメント機材交換phase-10)、[下関（19）](../README.md#下関の独自展示機力評価コメント機材交換phase-10)、[尼崎（13）](../README.md#尼崎の独自展示機力評価コメント機材交換phase-10)、[常滑（08）](../README.md#常滑の独自展示機力評価コメント機材交換phase-10)と浜名湖（06）は[独自展示・機力評価・コメント・機材交換の取得](../README.md#浜名湖の独自展示機力評価コメント機材交換phase-10)に対応済み。対象23場の候補と作業手順は[場別ブランチ一覧・着手順・完了チェック](stadium_branches.md)を参照。

## ブランチと完了の目安

| 順 | ブランチ名 | 完了の目安 |
|---:|---|---|
| 1 | `feature/setup-crawler` | Dockerから新CLIと既存の取得コマンドが動く |
| 2 | `feature/database-connection` | shared-mysqlに接続でき、失敗時にロールバックできる |
| 3 | `feature/open-api-client` | 元のJSONと取得履歴を保存・再読込できる |
| 4 | `feature/import-race-programs` | 番組と全枠が一致する |
| 5 | `feature/import-race-previews` | 展示前・展示後の状態を再現できる |
| 6 | `feature/import-race-results` | 同着・返還・不成立を含む結果を保存できる |
| 7 | `feature/backfill-races` | 失敗日から再開できる |
| 8 | `feature/collect-odds` | 大村の3時点と全国公式5画面・全7賭式を保存できる |
| 9 | `feature/collect-race-conditions` | 開催節・全国公式3ページ・走破タイム・人気順位を照合できる |
| 10 | `codex/phase7-omura` | 大村の独自展示・機力評価・コメントを保存し、機材の使用世代を照合できる |
| 11 | `feature/scheduled-crawling` | ミニPCで定期実行し再起動後に再開できる |
| 12 | `feature/crawler-monitoring` | 欠損・更新停止・バックアップを確認できる |
