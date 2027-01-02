# 取得と運用のリファレンス

[README](../README.md) で初回設定を済ませ、リポジトリ直下で実行してください。場独自の情報は[場別の取得手順](stadiums.md)にまとめています。

## 原文の取得

`crawler.py` は日付省略時に `today.json` を取得し、原文を gzip に保存します。`--print-json` で整形した JSON を標準出力に、保存先を標準エラーに出します。以下の操作に DB 接続は不要です。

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

`inspect-api` は場別にレース・枠・展示・気象・結果・払戻の件数を表示します。気象は展示時と本番を別々に数えます。`inspect-odds` は指定画面（既定は3連単）の組番数、数値のある件数、締切時表示、更新日時を表示します。場番号の既定値は大村（24）です。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-api --date 2026-09-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-odds --date 2026-09-10 --stadium 24 --race 3
```

日付を省略するとJST当日を対象にし、APIは `today.json` を使用します。取得時は解析前に `RAW_DATA_DIR/{open_api,odds3t,odds3f,odds2tf,oddsk,oddstf}/YYYY-MM-DD/` へ原文 gzip と取得情報（`*.meta.json`）を保存します。取得情報にはURL、UTC受信時刻、原文の相対パス、圧縮前のSHA-256が含まれます。両コマンドともDBへの書き込みはありません。

- `--print-json` を追加すると、正規化した明細を標準出力に表示します。小数は精度を保つため文字列で出力します。
- `--file` に保存済み原文のパスを指定すると通信せず再解析します。JSON・HTMLとそれぞれのgzipに対応します。過去分は開催日も指定してください。Composeではコンテナ内のパスを使います。
- 3連単は6艇全組発売で120通りを検証し、欠場などは元表示を残して倍率を `null` にします。対象レースが一致しない場合や表が欠けている場合はエラーで終了します。過去日の締切時オッズは締切前の観測に使用できません。

## 日別データのDB取り込み

初期化済みのスキーマに24場を登録してから実行します。`seed-stadiums` は既存の場名と、すでに入っている水面情報を保持します。公式資料で確認した正式名称、都道府県、水質、干満差、スタートライン位置のホーム側幅、独自展示の有無は、該当列がNULLのときだけ入れ、出典URLを `reference_urls` に残します。緯度・経度・スタート進行方位は未確認のためNULLのままです。尼崎のコース幅は公式図が55.937mで、列の小数2桁に丸めずに入らないためNULLです。江戸川の独自展示は公式の独自計測案内を確認できていないためNULLです。接続先スキーマ（既定は `boatrace`）に開催年を分けず取り込みます。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli seed-stadiums
docker compose run --rm -T crawler python -m boatrace_crawler.cli open-api --date 2026-12-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17
```

`open-api` は日付省略時に `today.json` を取得します。`import-raw` は通信せず、指定日（既定はJST当日）の `source_fetches` または `*.json.meta.json` に対応する原文を使います。旧 `crawler.py` が保存した取得情報のないファイルは解析専用です。

同日の取り込みはMySQLの名前付きロックで直列化します。取得履歴を先に登録し、受信時刻と取得IDの昇順で、1ファイルずつ変更のあった観測と公開時刻を確定します。払戻の訂正は結果一式を再保存します。解析・保存エラー時は後続の公開を止めます。原因を解消して同日の `import-raw` を再実行してください。後続が公開済みの場合は遅延投入を拒否します。過去日の確定版は実際に公開した時刻以降のみ利用可能です。

## 過去の一括取得

既存26表の環境は先に[差分SQL](#mysql-スキーマ)を確認してください。JSTの前日までを両端含みで指定します。接続先スキーマ（既定は `boatrace`）に開催年を分けず書き込みます。2025年などの手順は [過去の開催日](../README.md#過去の開催日2025年など) を参照してください。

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
| `archive_zip` | 2020年から前年まで。1月1日〜12月31日の通年のみ。原文は年初のディレクトリに保存し、全メンバーを同じ取得IDで一括公開。取得中はダウンロード量と保存済みの日を1行ずつ表示する |
| `programs_v3` / `results_v2` | 旧番組／結果の補完。結果から出走表を作成しない |

同じ範囲で再実行すると、完了済みの取得元・日（ZIPは年）をスキップします。`--force` は再取得です。保存済みの未公開原文は先に再処理し、失敗したらその対象の後続公開を止めます。独立した日を処理してから、失敗があれば非ゼロ終了します。修復後の原文は元のハッシュと一致する必要があります。取得・取り込みの成否は `collection_attempts`、実際の公開時刻は `source_fetches` で確認できます。Open API の `grade_number` は、対象日の節が公式日程または出走表で登録済みなら `meetings.grade_number` にも書きます。節内でコードが一意でないときは更新しません。

表示する件数は今回処理した原文の集計です。`stadium_days` は場数の日別合計、`preview_missing` は展示タイムがない枠の割合、`pending_results` は結果ブロック未掲載数、`missing_payouts` は結果があり払戻明細がないレース数です。未提供の指標は N/A です。過去版の取得日時を締切前に戻す処理はありません。

## 全24場の相対風向

[Open API v1の風向コード](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md)と全国公式の `is-windN` はスタートライン基準です。場別の回転補正は不要です。展示・結果別に `race_weather.relative_wind_direction` に追い風、向かい風、横風、無風を保存します。未判定はNULLです。

取得済み分は次のコマンドで再取得せず補完できます。旧版の多摩川・大村の「向い風」は「向かい風」、左右の横風は「横風」に統一します。原表記、取得・公開時刻は変わりません。

```bash
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-wind --start-date 2026-11-01 --end-date 2026-12-18
```

## 全国公式オッズ

事前に対象日の番組を `open-api` または `backfill` で取り込みます。既存のPhase 4スキーマにはバックアップ後に [003_phase5.sql](../schema/migrations/003_phase5.sql) を一度だけ適用してください。既存親は `odds3t`、予定・締切はNULLのままです。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-odds --date 2026-12-17 --stadium 24 --race 3 --mode closing --page all
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-odds --start-date 2026-12-01 --end-date 2026-12-17 --stadium 24 --page odds3t
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-odds --stadium 24 --mode scheduled
```

- `--race` 省略で指定場の登録済み全R、日付省略でJST当日です。`closing` と期間取得は既定で全画面を対象に、締切時表示を確認して公開します。再実行時は公開済みの画面をスキップします。`--force` は別履歴を残します。
- `scheduled` は毎分起動する単発コマンドです。番組も別途更新してください。最新の公開済み締切の10・5・1分前から各60秒間に取得を開始します。既定は大村の3連単です。`--page all` で5画面を順次取得します。締切変更前に取得した同じ残り分数の枠は再取得せず、過ぎた枠は補完しません。`live` は予定枠を消費せず手動で発売中の画面を記録します。
- `--page` は `odds3t`（3連単）、`odds3f`（3連複）、`odds2tf`（2連単・2連複）、`oddsk`（拡連複）、`oddstf`（単勝・複勝）から選べます。1画面内の賭式は一括公開し、失敗時はほかの画面を処理して非ゼロで終了します。
- `collect-odds` の単一R・単一画面に `--metadata RAW_DATA_DIR/画面名/開催日/ファイル名.html.meta.json` を付けると、原文とハッシュを照合して再処理します。公開済みの取得IDや公開時刻は変わりません。
- `repositories.odds.live_fetch` はタイムゾーン付きの予測時刻までに受信・公開済みで、取得時と予測時の両方の締切より前に利用できた発売中の取得IDを画面ごとに返します。明細は必ず `race_id` と `fetch_id` で結合してください。

## 全国公式の補完と期別成績

Phase 5の既存DBはバックアップ後に [004_phase6.sql](../schema/migrations/004_phase6.sql) を一度適用します。開催節履歴 `meeting_versions` を追加し、得点率は同一選手の複数区分を区別するため主キーに `stage_index` を追加します。旧行は0、新規は1始まりです。新規DBは初期化後に `seed-stadiums` を実行してください。

```sh
docker compose build crawler
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-official --date 2026-12-17 --stadium 24 --page meeting_schedule
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-official --date 2026-12-17 --stadium 24 --race 3 --page all
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-official --start-date 2026-12-15 --end-date 2026-12-17 --stadium 24 --page racelist
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-official --date 2026-12-17 --stadium 24 --unclassified-only
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-period --year 2026 --half 2
```

- `all` は出走表 `racelist`、直前 `beforeinfo`、結果 `raceresult` の3画面です。単独指定もできます。R省略時は1〜12R、未判定のみの場合は登録済みのレースが対象です。期間指定では成功済みの画面をスキップし、`--force` で再取得します。
- 出走表の見出しクラス `is-SGa` / `is-G1a` / `is-G1b` / `is-G2b` / `is-G3b` / `is-ippan` は [APIコード表](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md) のグレードコードへ変換し、`race_programs.grade_number` と節の `grade_number` に保存します。級別 `A1`〜`B2` と支部・出身地の表示も同コード表の番号にします。月間日程の色は凡例が `SG・PG1` と `G1・G2` をまとめるため、一意な `一般` と `G3` だけコード化します。凡例のオールレディース・ヴィーナスシリーズ・ルーキーシリーズ・マスターズリーグは `meeting_type` に残します。
- 節単位はRを省略し、月間日程 `meeting_schedule` または初日の分かる出走表の登録後に、前検 `rankingmotor`、得点率 `pointrank`、告知 `information` を個別指定します。前検は取得済みの節をスキップします。一般戦でタブが無くデータなしと明示された `pointrank`・`information` は `no_event` として記録します。欠場・帰郷は日付・R・登録番号を照合できる場合のみ反映します。風向は公式の画像クラスも保持します。
- `collect-period` は適用年と前期1・後期2を指定します。LZHの展開にはmacOSのtarまたはLinuxのbsdtar（Docker同梱）が必要です。開催日のない期別資料は適用期で管理します。
- どちらのコマンドも同じ対象を指定して `--metadata 原文の.meta.json` で単一画面・ファイルを再処理できます。取得IDと初回公開時刻を維持します。

## 外部データとコメント解析

現行DDLと `seed-stadiums` を使用します。以下はホスト側でMySQLへの接続を設定した場合の例です。

```sh
uv run python -m boatrace_crawler.cli register-surface --file examples/omura_surface.json
uv run python -m boatrace_crawler.cli collect-tide --date 2026-11-02 --stadium "$STADIUM" --station "$STATION" --kind predicted
uv run python -m boatrace_crawler.cli collect-tide --date 2026-11-02 --stadium "$STADIUM" --station "$STATION" --kind observed
uv run python -m boatrace_crawler.cli analyze-comments --date 2026-11-02 --stadium 24 --model "$MODEL"
```

- [大村の公式資料](https://www.boatrace.jp/owpc/pc/data/stadium?jcd=24)を基に、水質と干満差を登録します。資料ごとにJSONを分け、確認した項目だけを指定します。方位は `course_direction_deg`（真北0度、時計回り、360未満、小数2桁まで）です。指定した項目とその出典のみ更新します。場マスタは履歴を持たず、予測時点の自動抽出には含めません。
- `STADIUM` と `STATION` は水域を照合した場番号と気象庁の地点記号です。[天文潮位](https://www.data.jma.go.jp/kaiyou/db/tide/suisan/readme.html)は年別の潮位表基準面、[実測確定値](https://www.data.jma.go.jp/kaiyou/db/tide/genbo/format.html)は月別の観測基準面で、同じ高さとして扱えません。指定日（JST）の24時間だけ取り込みます。再処理は同じ引数に `--metadata 保存先.txt.meta.json` を追加します。
- `MODEL` はローカル推論サーバーで固定したモデル版です。127.0.0.1 の `/v1/chat/completions`（既定ポート11434、変更は `--port`）でJSON出力と指定したモデル名の返却が必要です。公開済みの日別コメントを1発言ずつ解析し、同一モデル・同一指示で解析済みの発言はスキップします。
- `pre_race_observations(session, race_id, at, include_external=True)` は公開済み潮位（実測は対象時刻も予測以前）と、出走選手の当日分で原文の公開・解析が間に合った前検、直前、更新の評価を追加します。対象Rの明記がある場合は同じRに限定します。事後・種別不明は除外します。

専用の `boatrace_phase8_test` に現行DDLと24場を用意し、`DB_NAME=boatrace_phase8_test BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_external.py` で確認できます。

## 定期実行・監視・バックアップ

既存の `open-api`、`collect-odds`、`collect-official`、`collect-stadium`、`collect-period` と同じサービスを、全開催場向けの単発ジョブから呼びます。手動確認は次のとおりです。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli job --help
docker compose run --rm -T crawler python -m boatrace_crawler.cli job realtime
```

| 日本時間 | ジョブ | 内容 |
|---|---|---|
| 01:00 | `daily-previous` | 前日の Open API 再取得、未確定の公式結果、未公開の締切時オッズ |
| 02:00 | `check-previous` | 前日の結果・締切時オッズ欠損、重複、未解消の未公開原文。取り逃した締切前オッズは欠測件数のみ |
| 03:00 | `backup` | `mysqldump` と `BACKUP_VERIFY_DB` への復元、テーブル件数の照合 |
| 05:00 | `morning-program` | 当日出走表・開催日程・特記・得点率。開催日程は全場で1回取得し、一般戦の特記・得点率は省略 |
| 05:30 | `morning-detail` | 前検と公開済みコメント・機力。未登録の節があれば開催日程を先に取得 |
| 06:00〜23:59 の10分ごと | `open-api` | 当日 Open API の取得と差分保存 |
| 06:00〜23:59 の毎分 | `realtime` | 締切10・5・1分前の予定オッズ、展示後の直前・独自展示、締切後の未公開結果と締切時オッズ |
| 起動時 | `resume` | 前日・当日の未公開原文の公開と当日 Open API。過ぎた予定オッズは補完しない |
| 毎月1日 04:00 | `monthly-period` | 当年の期別成績ファイルを再取得 |

- 同じジョブの多重起動はホストとコンテナ内のロックで拒否し、ログへ `skipped overlapping` を残します。実行日、場、R、取得件数、登録件数、所要時間、終了状態は標準出力と `JOB_LOG_DIR/jobs.jsonl` に書きます。
- `realtime` は `collect-odds --mode scheduled` と同じく、予定枠の60秒を過ぎた倍率を現在値で埋めません。欠測は `check-previous` と `monitor` が件数で示します。
- 全国公式サイトは1応答に約8〜11秒かかります。`realtime` は予定オッズ（3連単を優先）、展示、締切後の順に処理します。締切まで11秒未満なら予定取得を始めず、締切後に届いた予定取得は `missed_slot` として欠測にします。
- `realtime` の締切時オッズは締切1分後から取得します。締切から15分未満に発売中の表示が返った場合は `not_closed_yet` として次回以降に再取得し、同じレースの残りの画面も次回に回します。15分以降も発売中なら失敗です。`missed_slot` と `not_closed_yet` は原文を公開し、観測行を作らずに `collection_attempts.status=skipped` と理由を記録します。手動の `collect-odds` と `daily-previous` は従来どおり失敗にします。
- `realtime` の結果確認は締切6分後から始め、未掲載なら2分おき、締切30分以降は10分おきに再確認します。
- 結果画面の見出しが「レース中止」で、着順・払戻の表がないレースは、開催日の翌日以降（JST）に取得した画面に限り `cancelled` として `race_results` と `race_conditions` に保存します。対象は `daily-previous` と過去日の `collect-official` です。当日の「レース中止」は後から順延に変わることがあるため、当日の取得では従来どおり未確定として扱います。判定には原文の取得日時を使います。日タブが「順延」なら順延を優先します。`realtime` は23:59 JSTまで起動できるため、日付をまたいで受信した画面は翌日の取得として扱います。
- `check-previous` は、公開済みの `race_programs.day_label`（中止・順延）、`race_conditions.race_status` / `is_cancelled`、`race_results.result_status`（cancelled / postponed）、またはオッズ画面の `no_event` で中止・順延が記録されたレースを、結果と締切時オッズの欠損に数えません。観測は取得元ごとの最新版を使い、確定結果（finished / void）があるレースは対象外にしません。該当件数は `cancelled_races` に出します。
- `check-previous` の `unpublished` は、未公開原文が残る対象を1件ずつ数えます。同じ対象の後続の取得が公開済みなら `recovered` に数えます（`missed_slot` と `not_closed_yet` の見送りは除きます）。締切時オッズは、同じ画面の締切時オッズか中止の記録があれば解消とみなします。締切前の予定オッズの失敗は `scheduled_odds_failed` に件数だけ残します。残った欠損は、場・R・取得元・fetch_id・対象・失敗理由を1件ずつログに出します。
- 丸亀（15）は場公式の独自展示収集が未対応のため、全国公式の直前・結果・オッズだけを対象にします。
- バックアップの復元先は `DB_NAME` と別の専用スキーマにし、事前に空で作成します。ダンプは Git に含めません。ダンプと復元はストリームで処理します。MariaDB クライアントでは自己署名証明書の共有 MySQL 8 に接続できるよう、TLS 暗号化を残して証明書の検証だけを外します。`mysqldump` や `mysql` が失敗したときは、パスワードを伏せた標準エラーをジョブログに残します。
- `monitor` はジョブログの連続失敗、開催時間中の当日 Open API 更新、原文とバックアップ先の空き容量を見ます。Open API の更新は、当日フォルダの公開済み取得（`source_fetches.available_at_utc`）の最新時刻で見ます。番組行は変更時だけ追記するため、変更のない成功取得も更新に含めます。公開済みの取得が `MONITOR_STALL_MINUTES`（既定20分）より古いとき、または当日の公開がまだないときに失敗します。`MONITOR_MIN_FREE_MB` は環境のディスクに合わせて設定します。未設定なら監視は失敗します。
- 接続先スキーマ（既定は `boatrace`）に開催年を分けず書き込みます。2027年以降も同じスキーマを使います。
- 手順書の配置案では原文を HDD 側へ置く例として `HOST_DATA_DIR=/data/boatrace` があります。実際のマウントと共有 MySQL の保存先は環境で確認してください。機材の CPU や容量の数値要件はリポジトリでは定めません。

systemd の作業ディレクトリはリポジトリ直下です。`deploy/systemd/` の `__REPO_ROOT__` を実際のパスに置き換え、unit と timer を配置します。非対話実行では Compose の `run` に `-T` を付けます。

```sh
sudo cp deploy/systemd/boatrace-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now boatrace-resume.service
sudo systemctl enable --now boatrace-daily-previous.timer boatrace-check-previous.timer \
  boatrace-backup.timer boatrace-morning-program.timer boatrace-morning-detail.timer \
  boatrace-open-api.timer boatrace-realtime.timer boatrace-monitor.timer \
  boatrace-monthly-period.timer
```

日次 timer は `Persistent=true` で停止中の実行を再開します。毎分・10分ごとの timer は取り逃しを後追いしません。

## MySQL スキーマ

MySQL 8.0.16 以降の空の専用スキーマに、DDL 権限のあるユーザーで [29 テーブルの定義](../schema/boatrace.sql) を適用します。`init-db` は `crawler` と同じ接続設定を使います。対話実行で `DB_PASSWORD` が未設定の場合はパスワードを入力できます。

```sh
docker compose run --build --rm init-db boatrace.sql
docker compose run --rm crawler python -m boatrace_crawler.cli db-check
```

Phase 2 より前に初期化済みの場合は、対象スキーマで [差分 SQL](../schema/migrations/001_source_fetch_raw_path.sql) を一度適用します。`source_fetches.raw_path` に 512 文字を超える値や、新しい照合順序（`utf8mb4_bin`）で重複する値がある場合は事前に解消してください。`init-db boatrace.sql` はテーブルやビューがあるスキーマへの適用を拒否します。MySQL の DDL は途中まで適用される場合があるため、初期化に失敗したらテーブル一覧で状態を確認してください。独自のテーブル定義は [例](../schema/example.py) のように `metadata` に記述し、`init-db example.py` で作成できます。

Phase 3.4の26表がある場合は、バックアップ後に対象スキーマを選択し、[002_phase4.sql](../schema/migrations/002_phase4.sql) を一度だけ適用します。既存行はそのままで、新列はNULL、追加表は空から始まります。新規用DDLには反映済みです。途中で止まった場合は適用済みの列・表を確認し、未適用の文だけを実行してください。

## ローカルでの確認

```sh
uv sync --locked --python 3.14
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

MySQL 統合テストには、初期化済みの専用スキーマ `boatrace_phase2_test` が必要です。そのスキーマへの接続を設定してから `BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_publication.py` で実行します。

Phase 3.4〜5 の統合テストは、空の専用スキーマ `boatrace_phase34_test` を作成してから以下を実行します。DBホスト・ポートと認証情報はテスト用の接続先に合わせてください。初期化は初回のみです。

```sh
DB_NAME=boatrace_phase34_test uv run python init_db.py schema/boatrace.sql
DB_NAME=boatrace_phase34_test BOATRACE_TEST_MYSQL=1 uv run pytest
```

Phase 6は専用スキーマ `boatrace_phase6_test` に現行DDLを適用し、24場を登録後に実行します。

```sh
DB_NAME=boatrace_phase6_test BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_official.py
```

Phase 7は専用スキーマ `boatrace_phase7_test` に現行DDLを適用し、24場を登録後に実行します。

```sh
DB_NAME=boatrace_phase7_test BOATRACE_TEST_MYSQL=1 uv run pytest tests/test_omura.py tests/test_equipment.py
```
