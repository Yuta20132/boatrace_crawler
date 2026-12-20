# boatrace_crawler

Boatrace Open API の日別 JSON と全国公式サイトの全7賭式のオッズを取得・解析するクローラーです。原文の gzip 保存、共有 MySQL への取得履歴の登録、正規化データを公開するためのトランザクション処理を備えています。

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

`inspect-api` は場別にレース・枠・展示・気象・結果・払戻の件数を表示します。気象は展示時と本番を別々に数えます。`inspect-odds` は指定画面（既定は3連単）の組番数、数値のある件数、締切時表示、更新日時を表示します。場番号の既定値は大村（24）です。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-api --date 2026-09-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-odds --date 2026-09-10 --stadium 24 --race 3
```

日付を省略するとJST当日を対象にし、APIは `today.json` を使用します。取得時は解析前に `RAW_DATA_DIR/{open_api,odds3t,odds3f,odds2tf,oddsk,oddstf}/YYYY-MM-DD/` へ原文 gzip と取得情報（`*.meta.json`）を保存します。取得情報にはURL、UTC受信時刻、原文の相対パス、圧縮前のSHA-256が含まれます。両コマンドともDBへの書き込みはありません。

- `--print-json` を追加すると、正規化した明細を標準出力に表示します。小数は精度を保つため文字列で出力します。
- `--file` に保存済み原文のパスを指定すると通信せず再解析します。JSON・HTMLとそれぞれのgzipに対応します。過去分は開催日も指定してください。Composeではコンテナ内のパスを使います。
- 3連単は6艇全組発売で120通りを検証し、欠場などは元表示を残して倍率を `null` にします。対象レースが一致しない場合や表が欠けている場合はエラーで終了します。過去日の締切時オッズは締切前の観測に使用できません。

## 日別データのDB取り込み（Phase 3.4）

初期化済みのスキーマに24場を登録してから実行します。`seed-stadiums` は既存の場名と、すでに入っている水面情報を保持します。公式資料で確認した正式名称、都道府県、水質、干満差、スタートライン位置のホーム側幅、独自展示の有無は、該当列がNULLのときだけ入れ、出典URLを `reference_urls` に残します。緯度・経度・スタート進行方位は未確認のためNULLのままです。尼崎のコース幅は公式図が55.937mで、列の小数2桁に丸めずに入らないためNULLです。江戸川の独自展示は公式の独自計測案内を確認できていないためNULLです。開発用 `boatrace` の対象期間は [AGENTS.md](AGENTS.md#db変更と運用) を確認してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli seed-stadiums
docker compose run --rm -T crawler python -m boatrace_crawler.cli open-api --date 2026-12-17
docker compose run --rm -T crawler python -m boatrace_crawler.cli import-raw --date 2026-12-17
```

`open-api` は日付省略時に `today.json` を取得します。`import-raw` は通信せず、指定日（既定はJST当日）の `source_fetches` または `*.json.meta.json` に対応する原文を使います。旧 `crawler.py` が保存した取得情報のないファイルは解析専用です。

同日の取り込みはMySQLの名前付きロックで直列化します。取得履歴を先に登録し、受信時刻と取得IDの昇順で、1ファイルずつ変更のあった観測と公開時刻を確定します。払戻の訂正は結果一式を再保存します。解析・保存エラー時は後続の公開を止めます。原因を解消して同日の `import-raw` を再実行してください。後続が公開済みの場合は遅延投入を拒否します。過去日の確定版は実際に公開した時刻以降のみ利用可能です。

## 過去の一括取得（Phase 4）

既存26表の環境は先に下記の差分SQLを適用してください。JSTの前日までを両端含みで指定します。開発用のスキーマ名 `boatrace` では、DB書き込み対象を開催日2026-11-01〜2026-12-31に制限します。範囲外の日を含む指定は開始前に拒否します。2025年など期間外の開催日は [専用スキーマ](#開発用期間外の開催日2025年など) を使います。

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

同じ範囲で再実行すると、完了済みの取得元・日（ZIPは年）をスキップします。`--force` は再取得です。保存済みの未公開原文は先に再処理し、失敗したらその対象の後続公開を止めます。独立した日を処理してから、失敗があれば非ゼロ終了します。修復後の原文は元のハッシュと一致する必要があります。取得・取り込みの成否は `collection_attempts`、実際の公開時刻は `source_fetches` で確認できます。Open API の `grade_number` は、対象日の節が公式日程または出走表で登録済みなら `meetings.grade_number` にも書きます。節内でコードが一意でないときは更新しません。

表示する件数は今回処理した原文の集計です。`stadium_days` は場数の日別合計、`preview_missing` は展示タイムがない枠の割合、`pending_results` は結果ブロック未掲載数、`missing_payouts` は結果があり払戻明細がないレース数です。未提供の指標は N/A です。過去版の取得日時を締切前に戻す処理はありません。

## 開発用期間外の開催日（2025年など）

スキーマ名が `boatrace` のときは、`open-api`、`import-raw`、`fetch-raw`、`backfill` などのDB書き込みが開催日2026-11-01〜2026-12-31に限られます。2025年の取得・取り込みはこの制限を外さず、`boatrace` 以外の空の専用スキーマを使います。`DB_NAME` をそのスキーマ名にすると期間制限は掛かりません。取得時刻・公開時刻は実際の処理時刻のままです。過去分の番組取り込みでも、より新しい選手マスタを古い値や欠損で上書きしません。失敗した日は同じ日付を指定して再開できます。

接続ユーザーがそのスキーマを使えることを確認し、空のスキーマを作成してから現行DDLを適用します。スキーマ作成はこのリポジトリのコマンドには含まれません。

```sh
# 例: 空の boatrace_history を作成したあと
docker compose run --build --rm -e DB_NAME=boatrace_history init-db boatrace.sql
docker compose run --rm -T -e DB_NAME=boatrace_history crawler python -m boatrace_crawler.cli seed-stadiums
docker compose run --rm -T -e DB_NAME=boatrace_history crawler python -m boatrace_crawler.cli backfill --start-date 2025-06-01 --end-date 2025-06-01
```

ホストから実行する場合は `DB_NAME=boatrace_history` を付けて `init_db.py`、`seed-stadiums`、`backfill` または `open-api --date 2025-06-01` を実行します。DBに書かず原文だけ確認するときは `inspect-api --date 2025-06-01` を使います。同じ日の再実行は完了済みをスキップし、未公開の原文があれば先に再処理します。

2026年12月時点の `backfill --source auto` では、2025年の1日指定は日別v1、2025-01-01〜2025-12-31の通年指定は年別ZIPになります。この環境では通年のダウンロードは行いません。全国公式オッズや各場公式は、現行画面が過去開催日を返さない場合や、児島のように当日・翌日以外の新規取得を拒否する場合があります。場公式の2025年分が残っているかは、この変更では確認していません。

## 全24場の相対風向

[Open API v1の風向コード](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md)と全国公式の `is-windN` はスタートライン基準です。場別の回転補正は不要です。展示・結果別に `race_weather.relative_wind_direction` に追い風、向かい風、横風、無風を保存します。未判定はNULLです。

取得済み分は次のコマンドで再取得せず補完できます。旧版の多摩川・大村の「向い風」は「向かい風」、左右の横風は「横風」に統一します。原表記、取得・公開時刻は変わりません。

```bash
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-wind --start-date 2026-11-01 --end-date 2026-12-18
```

## 全国公式オッズ（Phase 5）

事前に対象日の番組を `open-api` または `backfill` で取り込みます。既存のPhase 4スキーマにはバックアップ後に [003_phase5.sql](schema/migrations/003_phase5.sql) を一度だけ適用してください。既存親は `odds3t`、予定・締切はNULLのままです。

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

## 全国公式の補完と期別成績（Phase 6）

Phase 5の既存DBはバックアップ後に [004_phase6.sql](schema/migrations/004_phase6.sql) を一度適用します。開催節履歴 `meeting_versions` を追加し、得点率は同一選手の複数区分を区別するため主キーに `stage_index` を追加します。旧行は0、新規は1始まりです。新規DBは初期化後に `seed-stadiums` を実行してください。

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
- 節単位はRを省略し、月間日程 `meeting_schedule` または初日の分かる出走表の登録後に、前検 `rankingmotor`、得点率 `pointrank`、告知 `information` を個別指定します。前検は取得済みの節をスキップします。欠場・帰郷は日付・R・登録番号を照合できる場合のみ反映します。風向は公式の画像クラスも保持します。
- `collect-period` は適用年と前期1・後期2を指定します。LZHの展開にはmacOSのtarまたはLinuxのbsdtar（Docker同梱）が必要です。開催日のない期別資料は適用期で管理します。
- どちらのコマンドも同じ対象を指定して `--metadata 原文の.meta.json` で単一画面・ファイルを再処理できます。取得IDと初回公開時刻を維持します。

## 大村の独自展示・機力・コメント（Phase 7.1〜7.3）

Phase 6のDBには [005_phase7.sql](schema/migrations/005_phase7.sql) を一度適用します。日別コメントの対象開催日 `racer_comments.page_date` と検索用索引が加わり、旧行の対象日はNULLです。新規用DDLには反映済みです。

先に番組を取り込んでください。大村（24）の登録済みレースを対象に、スマホ版出走表から枠別の独自展示と機力評価を取得します。展示前は機力のみ保存し、再取得時は前回から変化した枠を表ごとに追記します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --date 2026-12-17 --stadium 24 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --start-date 2026-12-01 --end-date 2026-12-17 --stadium 24
```

- 既定の `--page all` は指定R（省略時は登録済み全R）と全選手コメント1日1画面です。`--page race` は出走表のみ、`--page comments` は日別一覧のみでR指定は不要です。
- コメントは取得ごとに一覧全体を保存します。予測時点までに公開済みの取得IDを選び、レース後の追記を除外してください。発言の対象Rや掲載時刻が不明ならNULLです。過去分の取得・公開時刻も実際の処理時刻です。
- `backfill-stadium` はJST前日までの期間を両端含みで処理し、番組未登録日と成功済み画面をスキップします。展示前の画面と開催日中にしか取得していないコメントは再取得します。`--force` は成功済みも取得します。
- 原文再処理は `collect-stadium` に同じ日付と `--page race --race 3` または `--page comments` を指定し、`--metadata` に保存した `.html.meta.json` のパスを渡します。公開済みの取得IDと公開時刻は維持します。

## 大村の機材交換（Phase 7.4）

既存DBには [006_omura_equipment.sql](schema/migrations/006_omura_equipment.sql) を一度適用します。`motors` と `boats` に交換告知の `notice_fetch_id` を追加し、旧行はNULLで保持します。以下は24場を登録した専用スキーマでの例です。交換節の初日が5月のため、期間制限のある開発用 `boatrace` では実行できません。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 24 --start-date 2026-05-24
```

- モーターとボートの一斉交換を明記した展望と両成績表が一致したときだけ3原文を同時に公開します。成績表は現行世代のみです。過去世代の再処理は同じ日付を指定し、展望・モーター・ボートの順に `--metadata 原文の.meta.json` を3回付けます。
- 次の一斉交換の前日を前世代の使用終了日とします。新規番組は場・番号・開催日で世代を照合します。既存番組は書き換えず、`pre_race_observations` で予測時点に公開済みの資料から再照合します。世代を特定できないときはIDをNULLとします。

## 浜名湖の独自展示・機力評価・コメント・機材交換（Phase 10）

既存DBには [007_hamanako.sql](schema/migrations/007_hamanako.sql) を一度適用します。直前気配の「行き足」と「ピット離れ」を保存するため、`entry_motor_ratings` に `approach_rating` と `pit_exit_rating` を追加します。既存行では両列ともNULLです。新規DB用DDLには反映済みです。

先に[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでください。場番号を省略すると大村になります。浜名湖の `--page all`（既定）は次の4画面を各Rで取得します。

| `--page` | 浜名湖公式の画面 | 保存内容 |
|---|---|---|
| `race` | [独自展示](https://www.boatrace-hamanako.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | 一周・まわり足・直線（秒） |
| `comments` | [選手成績](https://www.boatrace-hamanako.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | 出足・伸足・回足と選手の前日コメント |
| `ratings` | [モーター評価・履歴](https://www.boatrace-hamanako.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=3&if=1) | 今回のモーター評価 |
| `before` | [直前予想](https://www.boatrace-hamanako.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=1&if=1) | 行き足・回り足・ピット離れ・モーター評価 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 06 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 06 --start-date 2026-12-12 --end-date 2026-12-17
```

- 各画面の取得元は `hamanako_<page>` です。独自展示と機力評価は変更のあった枠を追記します。機力評価は `source_fetches.source_kind` ごとに最新行を選びます。直前気配と履歴画面のモーター評価は別々の観測です。
- コメントは対象Rに紐づけて取得ごとに保存します。同日2走なら同じ発言が両Rに載る場合があります。「当日」欄は試運転記者の所見のため選手コメントから除きます。掲載時刻はNULLです。
- 展示前や直前気配が全枠空欄の場合は再取得対象です。原文再処理は単発コマンドでRと画面を指定し、例として `--page comments --metadata /app/data/raw/hamanako_comments/2026-12-17/対象ファイル.html.meta.json` を付けます。

### 浜名湖の機材世代

[モーターランキング](https://www.boatrace-hamanako.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-hamanako.jp/modules/datafile/?page=index_boat)で使用開始日と番号を照合します。2026年12月20日確認時点では開始日が異なります。いずれも開発用 `boatrace` の対象期間外です。次の例は現行DDLと24場を登録した専用スキーマで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 06 --kind motor --start-date 2026-04-09
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 06 --kind boat --start-date 2026-10-10
```

公式一覧は現行世代が対象です。同じ資料が開始日と番号を示すため `notice_fetch_id` と `fetch_id` は同一です。過去世代の再処理には当時の原文の `--metadata` を1件指定します。個別の部品交換は機材の世代交代に含めません。

他場の計画は[場別ブランチ一覧](document/stadium_branches.md)を参照してください。

## 唐津の独自展示・機力評価・コメント・機材交換（Phase 10）

2026-12-20に12月12日の1R・12Rを確認しました。番組を取り込んだ後に実行します。

| `--page` | 保存する内容 |
|---|---|
| `race` | [展示タイム](https://www.boatrace-karatsu.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&if=1&kind=2)の一周・まわり足・直線（秒）と展示評価（5段階） |
| `ratings` | [出走表・前日予想](https://www.boatrace-karatsu.jp/modules/yosou/group-syussou.php?day=20261212&race=1&if=1&kind=0)の出足・伸び足（◎○△×）と素性。欠場で機番が空の艇は評価を保存しません。 |
| `comments` | [選手コメント](https://www.boatrace-karatsu.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&if=1&kind=3)の前日（`previous_day`）と直前（`update`）。対象R別に取得し、履歴を除きます。発言時刻はNULLです。 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 23 --date 2026-12-12 --race 12
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 23 --start-date 2026-12-12 --end-date 2026-12-12
```

原文は `--page` と `--metadata` で1画面ずつ再処理します。[モーター](https://www.boatrace-karatsu.jp/modules/datafile/)と[ボート](https://www.boatrace-karatsu.jp/modules/datafile/?page=index_boat)の使用開始日は開発用DBの対象期間外です。専用テストDBで `collect-equipment --stadium 23 --kind motor --start-date 2026-09-16` と `collect-equipment --stadium 23 --kind boat --start-date 2026-03-17` を実行します。

## 丸亀の機材交換（Phase 10）

2026-12-20に[モーター](https://www.marugameboat.jp/asp/htmlmade/marugame/motor/motor02.htm)と[ボート](https://www.marugameboat.jp/asp/htmlmade/marugame/boat/boat02.htm)の使用開始日・番号を確認しました。開始日が開発用DBの対象期間外なので専用テストDBで実行します。再処理は各コマンドに `--metadata` で保存済みのメタデータを1件指定します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 15 --kind motor --start-date 2026-09-17
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 15 --kind boat --start-date 2026-06-25
```

非開催日の公式サイトでは過去の独自展示・機力評価・コメントの取得先が確認できず、丸亀の `collect-stadium` と `backfill-stadium` は未対応です。

## 三国の独自展示・コメント・機材交換（Phase 10）

2026-12-20に12月18日・19日分を確認しました。[独自展示](https://www.boatrace-mikuni.jp/modules/yosou/group-cyokuzen.php?day=20261218&race=1&kind=2&if=1)は一周・まわり足・直線（秒）を保存し、半周はNULLです。[選手成績](https://www.boatrace-mikuni.jp/modules/yosou/group-syussou.php?day=20261218&race=1&if=1)は当該Rの選手コメントだけを保存し、発言時刻はNULLです。評価欄は前日予想のため機力評価から除外します。番組の取り込み後に実行してください。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 10 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 10 --start-date 2026-12-18 --end-date 2026-12-19
```

再処理は `--page race` または `--page comments` と `--metadata` を指定します。[モーター](https://www.boatrace-mikuni.jp/modules/datafile/)と[ボート](https://www.boatrace-mikuni.jp/modules/datafile/?page=index_boat)は使用開始日が開発用DBの対象期間外です。専用テストDBで `collect-equipment --stadium 10 --kind motor --start-date 2026-03-07` を実行し、ボートは `--kind boat` に変更します。

## 津の独自展示・機力評価・コメント・機材交換（Phase 10）

2026-12-20に津公式の12月19日・20日分を確認しました。先に対象日の番組を取り込んでください。3画面ともレース単位で、選択中の開催日・R番号と枠別の登録番号を照合します。

| `--page` | 保存内容 |
|---|---|
| `race` | [オリジナル展示](https://www.boatrace-tsu.com/modules/yosou/group-tenji.php?day=20261219&race=12&kind=1&if=1)の一周・まわり足・直線（秒）。展示前の「表示するデータがありません」は未掲載です。 |
| `ratings` | [出走表](https://www.boatrace-tsu.com/modules/yosou/group-syussou.php?day=20261219&race=12&if=1)のモーター番号を番組と照合し、出足・伸足を画像の記号（`ico_mark01.png` から順に◎・○・△・×）で保存します。 |
| `comments` | [選手コメント](https://www.boatrace-tsu.com/modules/yosou/group-syussou.php?day=20261219&race=12&kind=1&if=1)の当該欄のみ。過去コメントは除外し、発言時刻はNULLです。 |

[モーター](https://www.boatrace-tsu.com/modules/datafile/?page=index_motorrank)は当節を含む右表、[ボート](https://www.boatrace-tsu.com/modules/datafile/?page=index_boat)は番号一覧を使います。使用開始日はどちらも確認時点で2026-12-10です。再処理は画面ごとに `--page` または機材の `--kind` と `--metadata` で対応する `.html.meta.json` を指定します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 09 --kind motor --start-date 2026-12-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-equipment --stadium 09 --kind boat --start-date 2026-12-10
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 09 --date 2026-12-19 --race 12
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 09 --start-date 2026-12-19 --end-date 2026-12-19
```

## 蒲郡の独自展示・機力評価・コメント・機材交換（Phase 10）

2026-12-20に蒲郡公式の12月17日・19日分と展示前の20日分を確認しました。先に対象日の番組を取り込んでください。

| `--page` | 取得単位と保存内容 |
|---|---|
| `race` | [オリジナル展示](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/time/time202612190701.htm)の一周・まわり足・直線（秒）。枠番と登録番号で番組を照合します。 |
| `ratings` | [番記者の機力診断](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/motor/motor202612190701.htm)の[日別データ](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/js/motor2026121907.js)を機番で全登録Rに対応付けます。モーターパワーは[前節までの実績で10段階](https://www.gamagori-kyotei.com/00help/00help.htm)。「新」や出足・伸び・回り足の記号も表示どおりに保存します。 |
| `comments` | [日別の前日記事・本日記事](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/js/comment2026121907.js)を登録番号別に `previous_day`・`same_day` として保存します。対象Rと発言時刻はNULL。随時更新のNEW記事は対象外です。 |

`--page all --race 1` でも日別データは全日分です。日別の2画面を個別に取得・再処理するときは `--race` を省略します。再処理には `--metadata` で各 `.js.meta.json` を指定します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 07 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 07 --start-date 2026-12-19 --end-date 2026-12-19
```

[公式出走表](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/pdf_A3/pdf_A32026121007.pdf)で使用開始日を確認した2026-08-11の世代に限り、[モーター](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/contents/01history/01history_motor0703.htm)・[ボート](https://www.gamagori-kyotei.com/asp/gamagori/kyogi/kyogihtml/contents/01history/01history_boat0703.htm)の履歴で集計開始日と番号を照合します。開発用 `boatrace` の期間外なので専用DBで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 07 --kind motor --start-date 2026-08-11
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 07 --kind boat --start-date 2026-08-11
```

## 常滑の独自展示・機力評価・コメント・機材交換（Phase 10）

[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでから実行します。浜名湖対応済みのDBに追加の列は不要です。既定の `--page all` で1Rあたり次の4画面を取得します。

| `--page` | 常滑公式の画面 | 取得元と保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-tokoname.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | `tokoname_race` 一周・まわり足・直線（秒） |
| `ratings` | [選手成績](https://www.boatrace-tokoname.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | `tokoname_ratings` 出足・伸足・回足 |
| `motor` | [モーター履歴](https://www.boatrace-tokoname.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=2&if=1) | `tokoname_motor_rating` 今回のモーター評価 |
| `comments` | [選手コメント](https://www.boatrace-tokoname.jp/modules/yosou/group-syussou.php?day=20261217&race=3&kind=1&if=1) | `tokoname_comments` 前日・直前の選手発言。記者所見と過去欄は除外 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 08 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 08 --start-date 2026-12-13 --end-date 2026-12-18
```

機力評価は取得元ごとに前回値と比較します。コメントの掲載時刻は不明のためNULLです。開催日中にしか取得していないコメントは過去取得で再確認します。原文再処理は単発コマンドに `--page` と `--metadata` を追加し、1レース1画面を指定します。

[モーター](https://www.boatrace-tokoname.jp/modules/datafile/)と[ボート](https://www.boatrace-tokoname.jp/modules/datafile/?page=index_boat)は各一覧の現行使用開始日を指定します。以下の開始日は開発用 `boatrace` の期間外です。現行DDLと24場を登録した専用スキーマで実行してください。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 08 --kind motor --start-date 2026-10-06
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 08 --kind boat --start-date 2026-06-29
```

## 尼崎の独自展示・機力評価・コメント・機材交換（Phase 10）

[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでから実行します。浜名湖対応の [007_hamanako.sql](schema/migrations/007_hamanako.sql) 適用済みのDBで利用できます。既定の `--page all` は1レースにつき4画面を取得します。

| `--page` | 尼崎公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-amagasaki.jp/modules/yosou/group-cyokuzen.php?day=20261217&race=3&kind=2&if=1) | 一周・まわり足（秒）。直線は非掲載のためNULL |
| `comments` | [選手成績](https://www.boatrace-amagasaki.jp/modules/yosou/group-syussou.php?day=20261217&race=3&if=1) | 前日・当日の選手発言。記者の目と過去欄は除外 |
| `ratings` | [モーター評価・履歴](https://www.boatrace-amagasaki.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=3&if=1) | 今回の評価画像を表示記号（◎○△×）に変換 |
| `before` | [直前予想](https://www.boatrace-amagasaki.jp/modules/yosou/group-yosou.php?day=20261217&race=3&kind=1&if=1) | 行き足・回り足・ピット離れ・モーター評価 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 13 --date 2026-12-17 --race 3
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 13 --start-date 2026-12-16 --end-date 2026-12-17
```

取得元は `amagasaki_<page>` です。機力評価は画面ごとに前回値と比較します。コメントは掲載されたRに紐づけ、掲載時刻はNULLとします。「１走後」など本番後と明記された発言は `post_race` として事前予測から除外します。開催日中にしか取得していないコメントは過去取得で再確認します。再処理は単発コマンドに `--page` と `--metadata` を追加し、1レース1画面を指定します。

[モーターランキング](https://www.boatrace-amagasaki.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-amagasaki.jp/modules/datafile/?page=index_boat)の現行使用開始日は2026年12月20日確認時点でともに2026年4月17日です。開発用 `boatrace` の期間外のため、現行DDLと24場を登録した専用スキーマで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 13 --kind motor --start-date 2026-04-17
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 13 --kind boat --start-date 2026-04-17
```

## 下関の独自展示・機力評価・コメント・機材交換（Phase 10）

[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでから実行します。既定の `--page all` は1レースにつき次の3画面を取得します。尼崎対応済みのDBに追加の列は不要です。

| `--page` | 下関公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-shimonoseki.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。全国共通の展示タイムは除外 |
| `ratings` | [選手成績](https://www.boatrace-shimonoseki.jp/modules/yosou/group-syussou.php?day=20261219&race=1&if=1) | モーター評価の出足・伸足・回足。画像を表示記号（◎○×△）に変換し、空欄はNULL |
| `comments` | [選手コメント](https://www.boatrace-shimonoseki.jp/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=3&if=1) | 前日コメントを対象Rに紐づける。過去コメントは除外し、発言日時はNULL |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 19 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 19 --start-date 2026-12-19 --end-date 2026-12-19
```

原文の再処理には単発コマンドで `--race`、`--page`、`--metadata` を指定します。取得元は `shimonoseki_<page>` です。

[モーターデータ](https://www.boatrace-shimonoseki.jp/modules/datafile/)と[ボートデータ](https://www.boatrace-shimonoseki.jp/modules/datafile/?page=index_boat)の使用開始日は2026年12月20日確認時点でともに2026年4月29日です。開発用 `boatrace` の対象期間外のため、専用のテストスキーマで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 19 --kind motor --start-date 2026-04-29
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 19 --kind boat --start-date 2026-04-29
```

## 若松の独自展示・機力評価・コメント・機材交換（Phase 10）

[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでから実行します。既定の `--page all` は1レースにつき次の2画面を取得します。下関対応済みのDBに追加の列は不要です。

| `--page` | 若松公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.wmb.jp/modules/yosou/group-cyokuzen.php?day=20261212&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。全国共通の展示タイムは除外 |
| `ratings` または `comments` | [選手成績](https://www.wmb.jp/modules/yosou/group-syussou.php?day=20261212&race=1&if=1) | 出足・伸足・回足の表示記号と対象Rの選手コメントを同じ取得IDで保存。発言日時はNULL |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 20 --date 2026-12-12 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 20 --start-date 2026-12-12 --end-date 2026-12-12
```

再処理は単発コマンドに `--race`、`--page`、`--metadata` を指定します。取得元は `wakamatsu_race` と `wakamatsu_ratings` です。

2026年12月20日確認時点で、[モーター](https://www.wmb.jp/modules/datafile/)の使用開始日は2026年11月25日、[ボート](https://www.wmb.jp/modules/datafile/?page=index_boat)は2026年6月11日です。ボートは開発用 `boatrace` の対象期間外のため、以下は専用テストスキーマで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 20 --kind motor --start-date 2026-11-25
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 20 --kind boat --start-date 2026-06-11
```

## 芦屋の独自展示・機力評価・コメント・機材交換（Phase 10）

[対象日の番組](#日別データのdb取り込みphase-34)を取り込んでから実行します。既定の `--page all` は1レースにつき3画面を取得します。若松対応済みのDBに追加の列は不要です。

| `--page` | 芦屋公式の画面 | 保存内容 |
|---|---|---|
| `race` | [オリジナル展示データ](https://www.boatrace-ashiya.com/modules/yosou/group-cyokuzen.php?day=20261219&race=1&kind=2&if=1) | 一周・まわり足・直線（秒）。共通の「展示」は除外 |
| `ratings` | [モーター履歴](https://www.boatrace-ashiya.com/modules/yosou/group-syussou.php?day=20261219&race=1&kind=1&if=1) | **前節評価**の原表記を `motor_rating` に保存。今節の出足・伸足・回足はNULL |
| `comments` | [出走表](https://www.boatrace-ashiya.com/modules/yosou/group-syussou.php?day=20261219&race=1&if=1) | 対象枠の選手コメント。発言日時はNULL。前節の短評と記者予想は除外 |

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 21 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 21 --start-date 2026-12-19 --end-date 2026-12-19
```

2026年12月20日確認時点で、[モーター台帳](https://www.boatrace-ashiya.com/modules/datafile/)と[ボートデータ](https://www.boatrace-ashiya.com/modules/datafile/?page=index_boat)の使用開始日はともに2026年4月16日です。開発用 `boatrace` の対象期間外のため専用テストスキーマで実行します。

```sh
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 21 --kind motor --start-date 2026-04-16
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 21 --kind boat --start-date 2026-04-16
```

## 外部データとコメント解析（Phase 8）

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

## 定期実行・監視・バックアップ（Phase 9）

既存の `open-api`、`collect-odds`、`collect-official`、`collect-stadium`、`collect-period` と同じサービスを、全開催場向けの単発ジョブから呼びます。手動確認は次のとおりです。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli job --help
docker compose run --rm -T crawler python -m boatrace_crawler.cli job realtime
```

| 日本時間 | ジョブ | 内容 |
|---|---|---|
| 01:00 | `daily-previous` | 前日の Open API 再取得、未確定の公式結果、未公開の締切時オッズ |
| 02:00 | `check-previous` | 前日の結果・締切時オッズ欠損、重複、未公開原文。取り逃した締切前オッズは欠測件数のみ |
| 03:00 | `backup` | `mysqldump` と `BACKUP_VERIFY_DB` への復元、テーブル件数の照合 |
| 05:00 | `morning-program` | 当日出走表・開催日程・特記・得点率 |
| 05:30 | `morning-detail` | 前検と公開済みコメント・機力 |
| 06:00〜23:59 の10分ごと | `open-api` | 当日 Open API の取得と差分保存 |
| 06:00〜23:59 の毎分 | `realtime` | 締切10・5・1分前の予定オッズ、展示後の直前・独自展示、締切後の未公開結果と締切時オッズ |
| 起動時 | `resume` | 前日・当日の未公開原文の公開と当日 Open API。過ぎた予定オッズは補完しない |
| 毎月1日 04:00 | `monthly-period` | 当年の期別成績ファイルを再取得 |

- 同じジョブの多重起動はホストとコンテナ内のロックで拒否し、ログへ `skipped overlapping` を残します。実行日、場、R、取得件数、登録件数、所要時間、終了状態は標準出力と `JOB_LOG_DIR/jobs.jsonl` に書きます。
- `realtime` は `collect-odds --mode scheduled` と同じく、予定枠の60秒を過ぎた倍率を現在値で埋めません。欠測は `check-previous` と `monitor` が件数で示します。
- 丸亀（15）は場公式の独自展示収集が未対応のため、全国公式の直前・結果・オッズだけを対象にします。
- バックアップの復元先は `DB_NAME` と別の専用スキーマにし、事前に空で作成します。ダンプは Git に含めません。
- `monitor` はジョブログの連続失敗、開催時間中の当日 Open API 更新、原文とバックアップ先の空き容量を見ます。`MONITOR_MIN_FREE_MB` は環境のディスクに合わせて設定します。未設定なら監視は失敗します。
- スキーマ名 `boatrace` は開催日 2026-11-01〜2026-12-31 以外の書き込みを拒否します。この制限は残します。2027年以降や期間外の検証では `DB_NAME` を `boatrace` 以外にしてください。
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

MySQL 8.0.16 以降の空の専用スキーマに、DDL 権限のあるユーザーで [29 テーブルの定義](schema/boatrace.sql) を適用します。`init-db` は `crawler` と同じ接続設定を使います。対話実行で `DB_PASSWORD` が未設定の場合はパスワードを入力できます。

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

## 桐生の独自展示・モーター素性・機材資料（Phase 10）

2026-12-20に12月1日・2日のスマホ版を確認しました。[直前情報](https://www.kiryu-kyotei.com/sp/ajax/ajax_cyokuzen.php?day=20261202&race=1)は半周・まわり足・直線（秒）を保存します。一周はNULLです。[出走表](https://www.kiryu-kyotei.com/sp/ajax/ajax_syussou.php?day=20261202&race=1)は節ごとのモーター素性（◎○△）を保存します。初おろしの節は素性が未掲載です。日付とRはURL、枠と登録番号は取り込み済み番組と照合し、素性は機番も照合します。記者コメントは選手発言から除外します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 01 --date 2026-12-02 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 01 --start-date 2026-12-01 --end-date 2026-12-02
```

再処理は `--page race` または `--page ratings` と `--metadata` を指定します。

### 桐生の機材資料

2026-12-20確認。[モーターランキング](https://www.kiryu-kyotei.com/modules/datafile/?page=index_motorrank)の入替告知から使用開始日とランキング掲載予定日を読み取ります。[ボートランキング](https://www.kiryu-kyotei.com/modules/datafile/?page=index_boatrank)では番号別の算出期間を表示します。未使用で期間が空の番号も残します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 01 --kind motor --as-of 2026-12-21
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 01 --kind boat --as-of 2026-12-02
```

機材ランキングのURLは現行画面固定です。`--as-of` はモーター告知の使用開始日またはボートの集計終了日と照合します。画面更新後は `--metadata` で保存時のメタデータを指定してください。モーター番号は12月25日掲載予定で、ボートは一斉交換日が未確認です。原文と未公開の取得履歴だけを保存します。[前日予想](https://www.kiryu-kyotei.com/modules/pdf/)のコメントはレース全体の寸評のため選手発言から除外します。

## 戸田の独自展示・機材資料（Phase 10）

2026-12-20に[公式画面](https://www.boatrace-toda.jp/index_open_pc.html)と[12月19日1Rの展示XML](https://www.boatrace-toda.jp/xml/kaisai/20261219/race_table_original_01.xml)を照合しました。番組を先に取り込みます。XMLに開催日・R番号・登録番号がないため日付とRはURLで、全艇の氏名と枠は番組と選手マスタで確認します。一周（rnd）、まわり足（cnr）、直線（str）を秒で保存します。ハイフンはNULLです。未掲載でHTTP 404なら取得失敗として再実行対象に残ります。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 02 --date 2026-12-19 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 02 --start-date 2026-12-19 --end-date 2026-12-19
docker compose run --rm -T crawler python -m boatrace_crawler.cli inspect-equipment --stadium 02 --kind motor --as-of 2026-12-14
```

[モーター](https://www.boatrace-toda.jp/data/motor_ranking.html)と[ボート](https://www.boatrace-toda.jp/data/boat_ranking.html)は節の終了日を指定します。ボートは `--kind boat`。番号別の算出期間のみ確認できるため世代登録は保留です。再処理は `--metadata` でXMLのメタデータを指定し、展示には `--page race` も付けます。記者寸評は選手発言から除外し、機力評価は未確認です。

## 江戸川の機力・展示評価・機材交換（Phase 10）

既存DBで江戸川の機力・展示評価を取り込む前に [008_edogawa.sql](schema/migrations/008_edogawa.sql) を一度適用してください。`original_exhibitions.exhibition_rating_mark` は表示記号用で、既存行はNULLです。

2026-12-20に[公式スマホ版の出走表](https://www.boatrace-edogawa.com/sp/index.php?day=20261218&page=yosou-syussou&race=1)と[出走表・直前情報の共通データ](https://www.boatrace-edogawa.com/sp/ajax/ajax_syussou.php?day=20261218&race=1)を確認しました。出足・伸足と展示評価（◎○△×）を1回の取得で保存します。`--page race` と `--page ratings` は同じ取得元です。展示評価は枠で照合し、独自の計測秒数は未確認です。波巧拙と記者予想は機力評価・選手発言から除外します。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 03 --date 2026-12-18 --race 1
docker compose run --rm -T crawler python -m boatrace_crawler.cli backfill-stadium --stadium 03 --start-date 2026-12-18 --end-date 2026-12-18
```

番組を先に取り込んでください。再処理は `--page race --metadata` に対応するメタデータを指定します。[モーター](https://www.boatrace-edogawa.com/modules/kouryaku/motor_seiseki.php)と[ボート](https://www.boatrace-edogawa.com/modules/kouryaku/boat_seiseki.php)は開発用DBの対象期間外です。専用テストDBで `collect-equipment --stadium 03 --kind motor --start-date 2026-05-11` を実行し、ボートは `--kind boat` に変更します。

## 平和島の機力評価・モーター交換（Phase 10）

2026-12-20に[おかぺんモーター評価](https://www.heiwajima.gr.jp/01motor/motor_assessment.htm)の11月16日更新分を確認しました。番組を先に取り込み、Rを指定せず実行します。対象日の登録済み全Rへ、評価・出足・伸びを記号のまま保存します。更新日が対象節の前検日と一致し、選手登録番号と機番の組が一致する必要があります。記者の短評は選手発言から除外します。非開催で独自展示は未確認です。

```sh
docker compose run --rm -T crawler python -m boatrace_crawler.cli collect-stadium --stadium 04 --date 2026-11-22 --page ratings
docker compose run --rm -T -e DB_NAME=boatrace_phase7_test crawler python -m boatrace_crawler.cli collect-equipment --stadium 04 --kind motor --start-date 2026-06-18
```

[新モーターの告知](https://www.heiwajima.gr.jp/00news/00news.htm)と評価表の集計開始日を照合し、当節掲載の44基を確認しました。ボートは交換日未確認です。URLは現行節固定なので、画面更新後は同じコマンドに `--metadata` を付けて当時の原文を指定します。機材の場合は告知、評価表の順で2件指定します。

## 多摩川の独自展示・機材交換（Phase 10）

[公式のオリジナル展示](https://www.boatrace-tamagawa.com/modules/yosou/oriten.php?day=20261218&race=1&if=1)を番組取り込み後に取得します。本文に開催日がないため日付は取得URL、Rは選択中のタブで確認します。 枠と登録番号を番組と照合し、一周・まわり足・直線を秒で保存します。記者予想は機力評価や選手発言に含めません。機材は公式一覧の使用開始日と指定日が一致するときに登録します。

```bash
python -m boatrace_crawler.cli collect-stadium --stadium 5 --date 2026-12-18 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 5 --start-date 2026-12-18 --end-date 2026-12-18
python -m boatrace_crawler.cli collect-equipment --stadium 5 --kind motor --start-date 2026-04-18
python -m boatrace_crawler.cli collect-equipment --stadium 5 --kind boat --start-date 2026-04-18
```

## びわこの独自展示・機材交換（Phase 10）

[公式のオリジナル展示](https://www.boatrace-biwako.jp/modules/yosou/cyokuzen.php?day=20261212&race=1&if=1&kind=2)を番組取り込み後に取得します。開催日とRを選択中のリンクで照合し、調整重量の行を除きます。 枠と登録番号を番組と照合し、一周・まわり足・直線を秒で保存します。記者予想は機力評価や選手発言に含めません。機材は公式一覧の使用開始日と指定日が一致するときに登録します。

```bash
python -m boatrace_crawler.cli collect-stadium --stadium 11 --date 2026-12-12 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 11 --start-date 2026-12-12 --end-date 2026-12-12
python -m boatrace_crawler.cli collect-equipment --stadium 11 --kind motor --start-date 2026-04-08
python -m boatrace_crawler.cli collect-equipment --stadium 11 --kind boat --start-date 2026-04-08
```

## 住之江の選手コメント・機材交換（Phase 10）

番組取り込み後、[新聞5社の特設サイト](https://boatrace-sp.jp/suminoe_yosou_comment/)の対象開催に限り、場・開催日・R・枠・登録番号を照合して選手コメントを保存します。発言時刻は不明のためNULLです。予想印は機力評価に含めません。独自展示は非開催で未確認です。機材一覧は種別ごとに現行の使用開始日を指定します。開発用DBの対象期間外の例は専用テストDBで実行してください。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 12 --date 2026-12-02 --page comments --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 12 --start-date 2026-12-02 --end-date 2026-12-02
python -m boatrace_crawler.cli collect-equipment --stadium 12 --kind motor --start-date 2026-03-23
python -m boatrace_crawler.cli collect-equipment --stadium 12 --kind boat --start-date 2026-03-23
```

## 鳴門の独自展示・機力評価・選手コメント・機材交換（Phase 10）

[出走表](https://www.n14.jp/modules/yosou/group-syussou.php?day=20261219&race=1&if=1)の出足・伸足と選手コメントは同じ原文から保存します。単独指定は `--page ratings` または `--page comments` です。独自展示の一周・まわり足・直線（race）と直前情報の英字の展示評価（before）は別の取得元として扱います。先に番組を取り込みます。4月開始の機材の確認には専用テストDBを使用します。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 14 --date 2026-12-19 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 14 --start-date 2026-12-19 --end-date 2026-12-19
python -m boatrace_crawler.cli collect-equipment --stadium 14 --kind motor --start-date 2026-04-11
python -m boatrace_crawler.cli collect-equipment --stadium 14 --kind boat --start-date 2026-04-11
```

## 児島の独自展示・機力評価・選手コメント・機材交換（Phase 10）

[専属記者予想](https://www.kojimaboat.jp/asp/kyogi/16/pc/syusso0101.htm)の出足・伸び足と選手コメントを同じ原文から保存します（ratings または comments）。[オリジナル展示](https://www.kojimaboat.jp/asp/kyogi/16/pc/st0201.htm)は一周・まわり足・直線の計測前は未掲載です。先に番組を取り込み、現在掲載中の開催日とRを指定します。URLが固定のため過去日の一括取得はできません。保存原文は元の開催日・R・画面と `--metadata` を指定して再処理できます。「明日」の表記は取得完了時のJST日付を基準に確認します。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 16 --date 2026-12-21 --race 1
python -m boatrace_crawler.cli collect-equipment --stadium 16 --kind motor --start-date 2026-12-10
python -m boatrace_crawler.cli collect-equipment --stadium 16 --kind boat --start-date 2026-11-16
```

モーターとボートの使用開始日は別々です。公式一覧に載った番号のみ登録します。

## 宮島の独自展示・機力評価・選手コメント・機材交換（Phase 10）

既存DBには [009_miyajima.sql](schema/migrations/009_miyajima.sql) を一度適用してください。「出足・回足」は合算評価のため `acceleration_turn_rating` に保存します。既存行はNULLです。番組を先に取り込み、[宮島公式](https://www.boatrace-miyajima.com/)の同じ応答から展示・評価・コメントを保存します。race、ratings、comments は同じ取得元です。コメントの更新時刻には日付がないため公開日時はNULLです。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 17 --date 2026-12-19 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 17 --start-date 2026-12-19 --end-date 2026-12-19
DB_NAME=boatrace_phase7_test python -m boatrace_crawler.cli collect-equipment --stadium 17 --start-date 2026-10-20
```

機材は[交換告知](https://www.boatrace-miyajima.com/news_detail.html?id=763)と[当節の抽選表](https://www.boatrace-miyajima.com/raceinfo_timerank.html)で確認した番号のみ登録します。表には年がないため、告知と同年で取得日と表示日が一致する場合に限定しています。

## 徳山の独自展示・機力評価・選手コメント・機材交換（Phase 10）

2026-12-21に12月16日・17日の画面を確認しました。番組を先に取り込んでください。[展示情報](https://www.boatrace-tokuyama.jp/tenji-keisoku/pc/?day=20261217&race=01)は一周・まわり足（秒）を保存し、直線は非提供のためNULLです。全国共通の展示タイムと気配は使いません。[出走表](https://www.boatrace-tokuyama.jp/modules/yosou/syussou.php?day=20261217&race=1&if=1)の出足・伸足・回足（凡例は◎○△）と選手コメントは同じ原文から保存します。単独指定は `--page ratings` または `--page comments` です。発言時刻はNULLです。表示データがない場合は未掲載です。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 18 --date 2026-12-17 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 18 --start-date 2026-12-16 --end-date 2026-12-17
```

[モーター](https://www.boatrace-tokuyama.jp/modules/datafile/)と[ボート](https://www.boatrace-tokuyama.jp/modules/datafile/?page=index_boat)は使用開始日と番号を同じ資料で照合します。2026-12-21確認時点のモーター開始日は開発用DBの対象期間外です。ボートは `collect-equipment --stadium 18 --kind boat --start-date 2026-11-15` です。

## 福岡の独自展示・機力評価・選手コメント・機材交換（Phase 10）

2026-12-21に12月18日の画面を確認しました。番組を先に取り込んでください。[展示情報](https://www.boatrace-fukuoka.com/modules/yosou/tenji_info.php?day=20261218&race=1&if=1)は一周・まわり足・直線（秒）を保存します。展示評価は満点の凡例が無いため保存しません。[出走表](https://www.boatrace-fukuoka.com/modules/yosou/syussou.php?day=20261218&race=1&if=1)の出足・まわり足・伸び足（◎○△×）と当該Rの選手コメントを同じ原文から保存します。過去コメントは除き、発言時刻はNULLです。

```sh
python -m boatrace_crawler.cli collect-stadium --stadium 22 --date 2026-12-18 --race 1
python -m boatrace_crawler.cli backfill-stadium --stadium 22 --start-date 2026-12-18 --end-date 2026-12-18
```

[ボート成績](https://www.boatrace-fukuoka.com/modules/datafile/?page=index_boat)は使用開始日と番号を照合します。2026-12-21確認時点の開始日は開発用DBの対象期間外なので、専用テストDBで `collect-equipment --stadium 22 --kind boat --start-date 2026-02-18` を実行します。モーター成績には使用開始日が無いため、福岡のモーター世代は登録しません。
