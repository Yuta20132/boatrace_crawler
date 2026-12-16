# boatrace_crawler 実装手順書

最初の目標は、指定した開催日の全国のレースデータを1コマンドで取得し、元のJSONとMySQLの12テーブルに保存できる状態にすること。次に、大村の締切前オッズと独自展示を継続収集しながら、過去データを取り込む。

- 対象リポジトリは [Yuta20132/boatrace_crawler](https://github.com/Yuta20132/boatrace_crawler)。計画時の基準は `feature/create_table`。
- [DB設計書](https://chatgpt.com/library?file_id=libfile_369863e1e4f881918af11e3b55d3ec10&account_id=personal) と [MySQL作成SQL](https://chatgpt.com/library?file_id=libfile_a9e29ece5f608191b9347a2d154b37a5&account_id=personal) に全26テーブルの取得元・カラム定義を記載。
- 実行環境は Python 3.14、uv、Docker Compose、共有MySQL。開発はMac、定期実行はUbuntu ServerのミニPCを想定する。
- 文中の `python -m boatrace_crawler.cli` は実装予定のインターフェース。現行の取得処理は `python crawler.py` で呼び出す。

## 進め方

| Phase | 作業 | 優先度 | 工数の目安 |
|---|---|:---:|---:|
| 1 | PythonパッケージとDocker構成の整理 | S | 半日 |
| 2 | DB接続と共通処理 | S | 半日〜1日 |
| 3 | Open APIから1日分を取得して保存 | S | 2〜3日 |
| 4 | 過去データの一括取得 | S | 1日 |
| 5 | 締切前オッズの蓄積 | S | 1〜2日 |
| 6 | 全国公式サイトの補完情報 | A | 2〜3日 |
| 7 | 大村から各場の独自情報へ拡張 | S | 5〜10日以上 |
| 8 | 潮位・コメント解析 | B | 2〜3日 |
| 9 | 定期実行・監視・バックアップ | S | 1〜2日 |

工数は実装作業の概算。過去データの取得待ちや開催日の検証で日数が増える場合がある。Phase 9のうち日次収集はPhase 3の完了時点、オッズはPhase 5の完了時点から動かす。

```mermaid
flowchart TD
    A["1 構成整理"] --> B["2 DB接続・共通処理"]
    B --> C["3 日別APIの保存"]
    C --> D["4 過去データ"]
    C --> E["5 時系列オッズ"]
    C --> F["6 全国公式情報"]
    F --> G["7 各場独自情報"]
    G --> H["8 潮位・コメント解析"]
    C --> I["9 定期実行・監視"]
    E --> I
    H --> I
    D --> J["学習用データの検証"]
    I --> J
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

空の専用スキーマに初めて26テーブルを作る場合のみ、DDL権限のあるユーザーで実行する。作成済みの場合は接続とテーブル一覧の確認へ進む。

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

## Phase 3　Open APIの日別データを保存する

[配信元](https://boatraceopenapi.github.io/)・[v1スキーマ](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/schema.md)・[コード一覧](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md)

```text
https://boatraceopenapi.github.io/api/v1/{YYYY}/{YYYYMMDD}.json
```

### 3.1 保存順序

日別JSONから `programs.stadiums[S].races[N]` を順番に取り出し、以下ではこれをRと表す。Bは枠番号。キー文字列を整数化し、本文の開催日・場・レース番号と照合する。

| 順 | テーブル | 入力 | 保存方法 |
|---:|---|---|---|
| 1 | stadiums | コード一覧 | 24場を初期登録 |
| 2 | source_fetches | 取得URL・時刻・原文パス・ハッシュ | 取得ごとに1行 |
| 3 | racers | R.racers[B].number、name。必要に応じて結果で補完 | 登録番号でUPSERT |
| 4 | races | R.date、場番号、レース番号 | 3項目でUPSERT |
| 5 | race_entries | race_id、枠番B | 複合キーでUPSERT |
| 6 | race_programs | R.closed_at、title、grade_number等 | 変更時に追記 |
| 7 | entry_programs | R.racers[B] | 変更時に追記 |
| 8 | entry_previews | R.preview.racers[B] | 公開後、変更時に追記 |
| 9 | race_weather | R.preview、R.result | previewとresultを区別して追記 |
| 10 | race_results | R.result | 結果一式の更新時に追記 |
| 11 | entry_results | R.result.racers[B] | 親の結果と同じ取得版で保存 |
| 12 | payouts | R.result.payouts[賭式][添字] | 全要素を親と同じ取得版で保存 |

開催節・機材世代の対応が確定するまでmeeting_id、motor_id、boat_idにはNULLを許容する。既存の選手マスタを過去の氏名や欠損で上書きしない。

### 3.2 解析・更新処理

```mermaid
flowchart TD
    R["日別JSONからレースを抽出"] --> P["出走表"]
    R --> V["直前情報"]
    R --> T["結果"]
    P --> A["番組・選手・機材"]
    V --> B["展示・直前気象"]
    T --> C["着順・決まり手・本番気象"]
    T --> D["払戻・返還"]
```

- 出走表の平均ST、展示ST、本番STは別々の列へ保存する。フライングの負数、出遅れや欠場のNULLを維持する。
- 直前情報・結果が未公開の空ブロックは公開済みとして登録しない。中止・順延は原表記も残す。
- 比較対象は取得IDや取得日時を除いた正規化済みの値。結果・着順・払戻は全体で比較し、払戻だけの訂正時も同じ版で一括保存する。
- 同着で同じ賭式に複数の払戻がある場合は配列をすべて保存する。未掲載値は0に置換しない。

### 3.3 実装するCLI

```bash
# 指定日の取得とDB保存
docker compose run --rm crawler python -m boatrace_crawler.cli open-api --date 2026-12-01

# 当日分（JST）
docker compose run --rm crawler python -m boatrace_crawler.cli open-api

# 保存済みの同日ファイルを取得時刻順に再処理
docker compose run --rm crawler python -m boatrace_crawler.cli import-raw --date 2026-12-01
```

### 3.4 最初のマイルストーンの完了条件

- [ ] 日別JSONを1回取得し、gzipから元の本文を復元できる。
- [ ] 上記12表で原文に対応する行数と値を照合できる。
- [ ] 同じファイルを2回取り込んでも行数が増えない。
- [ ] 同じ内容の別時刻の取得では取得履歴だけが増える。
- [ ] 展示前、展示後、結果確定後の順に再生して、それぞれの時点の情報を取得できる。
- [ ] 欠場、中止、順延、フライング、同着、不成立、返還をテストできる。
- [ ] 保存途中の例外で部分的なデータが公開されず、同じ原文から再開できる。

確認用SQL。レース数と枠数を日別・場別に集計し、原文と照合する。

```sql
SELECT r.race_date, r.stadium_number, COUNT(DISTINCT r.id) AS races_count,
       COUNT(e.entry_number) AS entries_count
FROM races AS r
LEFT JOIN race_entries AS e ON e.race_id = r.id
WHERE r.race_date = '2026-12-01'
GROUP BY r.race_date, r.stadium_number
ORDER BY r.stadium_number;
```

## Phase 4　過去データの一括取得

1. 対象年を配信元の対応期間と照合する。2026年時点の例では2025〜2026年を通常API、2022〜2024年を[アーカイブ](https://github.com/boatraceopenapi/api-archive)から取得する。
2. 1日、7日、1か月、1年、5年の順に増やす。長期分は年別ZIPから日ごとに取り出し、Phase 3と同じ解析・保存処理に渡す。
3. 日ごとに処理済み・失敗・未取得を記録する。再開時は正常完了分をスキップし、失敗日を再試行できるようにする。
4. 開催数、艇数、展示の欠損率、結果未確定数、払戻欠損を集計する。後日取得した最終版は取得当時の締切前データと区別して評価する。

```bash
docker compose run --rm crawler python -m boatrace_crawler.cli backfill \
  --start-date 2022-01-01 --end-date 2026-12-15
```

## Phase 5　時系列オッズの収集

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

- 取得予定時刻・実際の取得時刻・ページの更新時刻は区別する。予定枠の重複防止は追加設計。例としてodds_snapshotsにscheduled_at_utcを追加し、race_idとの組に一意制約を付ける。失敗時や締切変更時の再判定も行う。
- 取得に遅れた場合は実際の時刻で保存し、取り逃した過去の倍率を現在の値で補完しない。締切時表示のフラグを記録する。
- 6艇全組発売なら1回120通り。3時点で親3行・明細360行を確認する。欠場・発売停止の表示も原文で残す。
- 締切5分前に開始した取得が予測時刻に間に合わなければ、それ以前に利用可能だった観測を使う。

## Phase 6　全国公式サイトの補完情報

| 順 | 取得対象 | 保存先 | 取得ページ・ファイル |
|---:|---|---|---|
| 1 | 開催節・期間 | meetings | [全国公式の開催日程](https://www.boatrace.jp/owpc/pc/site/index.html) |
| 2 | 前検タイム・抽選機材 | pre_inspections | [rankingmotor](https://boatrace.jp/owpc/pc/race/rankingmotor?hd=20261009&jcd=24) |
| 3 | 進入固定・安定板・周回短縮 | race_conditions | [beforeinfo](https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20251214&jcd=24&rno=7) |
| 4 | 欠場・帰郷の対象確認 | race_conditions | [information](https://boatrace.jp/owpc/pc/race/information?hd=20251220&jcd=12) |
| 5 | 得点率・順位・減点 | meeting_standings | [pointrank](https://www.boatrace.jp/owpc/pc/race/pointrank?hd=20261216&jcd=24) |
| 6 | プロフィール・期別成績 | racers、racer_period_stats | [公式ダウンロード](https://www.boatrace.jp/owpc/pc/extra/data/download.html)・[固定長レイアウト](https://www.boatrace.jp/owpc/pc/extra/data/layout.html) |

URL中のhdは開催日、jcdは2桁の場番号、rnoはレース番号。ページの表示日・場・R番号も照合する。前検は節単位で収集し、選手登録番号で結合する。期別成績の勝率は100、複勝率は10で割って格納する。

## Phase 7　各場独自データの収集

[大村予想サイト](https://omurakyotei.jp/yosou/)と[全選手コメント](https://www.omurakyotei.jp/yosou/comment.php)から着手する。

| 入力 | 保存先 | 解析時の注意 |
|---|---|---|
| 一周・まわり足・直線・展示評価・S/D | original_exhibitions | 表示順ではなく艇番で照合。評価の満点も保存 |
| モーター総合・出足・伸足・回足 | entry_motor_ratings | 画像・記号は凡例を確認し原表記を保持 |
| 選手コメント | racer_comments | 発言時点・公開時刻・レース後の追記を区別 |
| 交換告知・使用開始日 | motors、boats | 場・機材番号・使用期間で世代を識別 |

1. 大村の過去ページと開催中ページで解析を確認する。
2. 浜名湖・常滑・尼崎・下関・若松・芦屋は共通URL形式を利用し、列名と計測区間の差を場別に設定する。
3. 蒲郡・津の機力評価、三国・丸亀・唐津のコメントを追加する。
4. 残りの場は掲載状況を確認して対応する。半周ラップと一周は別列にする。未掲載・未計測・解析失敗をログで区別する。

HTMLはBeautifulSoupとlxmlで解析する。動的描画が必要なページにPlaywrightを導入する。各サイトの利用条件とアクセス間隔を確認し、同じページを複数の解析処理で共有する。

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
| 月1回 | 選手マスタと期別ファイルの更新確認 |

- systemdの作業ディレクトリはリポジトリ直下とし、非対話実行ではComposeのrunに `-T` を指定する。
- 同じジョブの多重起動を防ぎ、実行日・対象場・R番号・取得件数・登録件数・所要時間・終了状態を記録する。
- 再起動後は取得可能な日別データから再開する。取り逃した締切前オッズは欠測として集計する。
- 失敗の連続、当日データの更新停止、空き容量を監視する。バックアップは別の検証用DBへの復元で確認する。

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
| 8 | `feature/collect-odds` | 大村の3時点を取得できる |
| 9 | `feature/collect-race-conditions` | 開催節と全国公式の追加情報を結合できる |
| 10 | `feature/collect-omura` | 大村の独自展示と評価を艇番で結合できる |
| 11 | `feature/scheduled-crawling` | ミニPCで定期実行し再起動後に再開できる |
| 12 | `feature/crawler-monitoring` | 欠損・更新停止・バックアップを確認できる |
