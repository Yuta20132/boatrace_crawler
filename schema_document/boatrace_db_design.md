# boatrace_crawler｜競艇予測用データベース設計書
MySQL 8.0.16 以降・InnoDB・utf8mb4。[現行DDL](../schema/boatrace.sql) は01〜27・35の28表。02・09〜16の追加列と35は[Phase 4差分](../schema/migrations/002_phase4.sql)にも反映済み。17の追加列と27は[Phase 5差分](../schema/migrations/003_phase5.sql)に反映済み。28〜34の7表は[実装手順書](../document/boatrace_crawler_implementation.md)のPhase 6で段階的に適用する設計で、適用後は35表となる。旧DBの行ID・更新時刻・集計済み最新値は引き継がない。

## 取得元と保存単位
| 番号 | テーブル | 取得元コメント・1行の単位 |
|---:|---|---|
| 01 | `source_fetches` | クローラーのHTTP応答・保存処理｜取得1回 |
| 02 | `stadiums` | APIコード表・各場の公式水面図・管理者設定｜1場 |
| 03 | `racers` | Open APIと全国公式の期別成績ファイル｜選手登録番号ごと |
| 04 | `meetings` | 全国公式の開催日程・Open API｜場ごとの1開催節 |
| 05 | `motors` | 各場公式の交換告知・機材履歴｜モーターの1使用世代 |
| 06 | `boats` | 各場公式の交換告知・機材履歴｜ボートの1使用世代 |
| 07 | `races` | Open APIの日別番組｜開催日・場・R番号 |
| 08 | `race_entries` | Open APIの出走表の枠キー｜レースごとに1〜6枠 |
| 09 | `race_programs` | Open APIのレース直下｜レース別番組の各版 |
| 10 | `entry_programs` | Open APIのracers｜枠別出走表の各版 |
| 11 | `entry_previews` | Open APIのpreview.racers｜枠別の展示情報 |
| 12 | `race_weather` | Open APIのpreviewとresult｜レース別・時点別気象 |
| 13 | `race_conditions` | 全国公式 beforeinfo・information・開催告知｜レースごとの条件更新 |
| 14 | `race_results` | Open APIのresult｜レース結果の各版 |
| 15 | `entry_results` | Open APIのresult.racers｜艇別本番結果 |
| 16 | `payouts` | Open APIのresult.payouts｜賭式ごとの払戻1件 |
| 17 | `odds_snapshots` | 全国公式オッズ｜1画面の取得1回 |
| 18 | `trifecta_odds` | 全国公式 odds3t｜1回の取得内の1組番 |
| 19 | `original_exhibitions` | 各場公式の展示表（大村 OM・三国）｜枠別の独自計測 |
| 20 | `entry_motor_ratings` | 大村公式 OM｜枠別の記者評価 |
| 21 | `racer_comments` | 大村公式 CM・OM｜取得ページ内の1発言 |
| 22 | `pre_inspections` | 全国公式 rankingmotor｜開催節・選手別の前検記録 |
| 23 | `tide_observations` | 気象庁の潮位表・潮位観測資料｜場に割り当てた地点・対象時刻・資料版 |
| 24 | `meeting_standings` | 全国公式 pointrank｜開催節・選手ごとの得点率の各版 |
| 25 | `racer_period_stats` | 全国公式のレーサー期別成績ファイル｜選手・適用期・取得版 |
| 26 | `racer_comment_analyses` | 自前のLLM推論｜発言・モデル版・指示版ごとの解析結果 |
| 27 | `other_odds` | 全国公式4画面｜3連単以外の賭式・組番ごとの倍率 |
| 28 | `racer_stat_snapshots` | 艇国データバンク｜選手の通算成績1取得 |
| 29 | `racer_grade_stats` | グレード別成績・着順｜1区分 |
| 30 | `racer_lane_stats` | 艇番別成績・進入コース｜1枠 |
| 31 | `racer_course_stats` | コース別成績｜1進入コース |
| 32 | `racer_course_winning_methods` | コース別決まり手｜1コース・1決まり手 |
| 33 | `racer_venue_stats` | 場別成績｜1場 |
| 34 | `meeting_versions` | 公式日程・出走表｜開催節の公表版 |
| 35 | `collection_attempts` | 通信・解析・公開の実行記録｜1試行 |

## データ源と表記

| 略号 | 取得先と粒度 |
|---|---|
| API | [Boatrace Open API](https://boatraceopenapi.github.io/) の日別JSON。URLは `/api/v1/YYYY/YYYYMMDD.json`。過去年は配信元のアーカイブを使用。[v1スキーマ](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/schema.md)・[コード表](https://github.com/boatraceopenapi/api/blob/gh-pages/docs/v1/codes.md) |
| R | `programs.stadiums[S].races[N]`。Sは場番号、Nはレース番号の文字列キー |
| E / P / T | E = `R.racers[B]`、P = `R.preview.racers[B]`、T = `R.result.racers[B]`。Bは枠番の文字列キー |
| 旧API | 旧版で使用した日別 `programs/v3`（番組）と `results/v2`（結果）。取得可否・項目の意味を原文で確認して用いる |
| 公式HTML | 全国公式 `racelist`（出走表）、`beforeinfo`（直前情報）、`raceresult`（結果・払戻） |
| 通算 | 艇国データバンク `https://boatrace-db.net/racer/aresult/regno/{登録番号}/` の7表。公式の期別資料と集計期間が異なる |
| OD | [全国公式の3連単オッズ実例](https://boatrace.jp/owpc/pc/race/odds3t?hd=20260910&jcd=24&rno=3)。開催日 hd、場 jcd、R番号 rno を指定。[更新時刻・締切時表示の説明](https://www.boatrace.jp/owpc/pc/extra/about.html) |
| OM | [大村公式のレース別出走表](https://omurakyotei.jp/yosou/sp/syussou/?day=20160629&race=08) の直前情報・選手コメント・モーター評価欄。[現行画面](https://alb.omurakyotei.jp/yosou/sp/syussou/) |
| CM | [大村・全選手コメント一覧](https://www.omurakyotei.jp/yosou/comment.php)。節・選手単位の発言。レース後の追記もある |
| INS | [全国公式の前検タイム・モーター抽選](https://boatrace.jp/owpc/pc/race/rankingmotor?hd=20261009&jcd=24)。開催節ごとの選手別表 |
| 期別 | [公式の期別成績](https://www.boatrace.jp/owpc/pc/extra/data/download.html)・[固定長レイアウト](https://www.boatrace.jp/owpc/pc/extra/data/layout.html)。適用年・前後期と算出対象期間は別項目 |
| 公式日程 | [全国公式の開催情報](https://www.boatrace.jp/owpc/pc/site/index.html) と各場の開催日程。機材の交換は[公式告知の例](https://www.boatrace.jp/owsp/sp/site/stadium_info/2019/03/10628/)を参照 |
| 公式レース | [直前情報](https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20251214&jcd=24&rno=7)・[特記事項](https://boatrace.jp/owpc/pc/race/information?hd=20251220&jcd=12)・[得点率一覧](https://www.boatrace.jp/owpc/pc/race/pointrank?hd=20261216&jcd=24)。URLの日付・場・対象Rは取得ごとに差し替える |
| 水面・展示 | [宮島の水面特性例](https://www.boatrace-miyajima.com/surface.html)・[三国の半周計測](https://www.mikuniks-web.jp/races)。計測区間・提供項目は場別に確認 |
| 潮位 | 気象庁の[天文潮位の形式](https://www.data.jma.go.jp/kaiyou/db/tide/suisan/readme.html)と[観測資料](https://www.data.jma.go.jp/kaiyou/db/tide/genbo/)。対象地点と場の対応は手動で検証 |

## 結合・取得時点の扱い

- 例として大村12Rの1号艇なら、日別JSONの `programs.stadiums["24"].races["12"].preview.racers["1"].exhibition_time` を `entry_previews.exhibition_time_sec` に入れる。枠番は1、展示進入と本番進入は別列。選手は登録番号で結合する。
- 開催日はJSTの日付、日時はUTCで保存する。必須はNOT NULL、任意はNULL可。PKは主キー、UNIQUEは重複防止、FKは外部キー。観測値の未掲載・未計測はNULL、確認済みの空配列は []。ページ全体の取得失敗は観測行を作らない。
- 観測テーブルは予測時点までに利用できた最新版を、表ごとの単位で選ぶ。全表のfetch_idを一致させると、独立した取得元や更新頻度の違いで行が欠落する。払戻とオッズの明細は親と同じfetch_idで結合する。
- マスタの最新表記・終了日・引退日は管理用。学習では当時の出走表と公表済みの資料を優先する。機材の期間重複、場と開催節の不一致、別場の機材IDの混入はPython側で検査する。世代が不明な使用履歴は番号のみ保持する。
- 固定長ファイルは公式の該当年の桁数で読み、小数点補正を行う。場別の手動データや未確認の項目は、出典が確定するまでNULL。LLM評価の尺度は本設計の提案値である。


## 01　`source_fetches`

**テーブルコメント**　クローラーのHTTP応答・保存処理｜取得1回

`PRIMARY KEY (id)`  
`UNIQUE KEY uq_source_fetches_raw_path (raw_path)`<br>
`INDEX (source_kind, fetched_at_utc)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `id` | BIGINT UNSIGNED | 必須 | MySQL AUTO_INCREMENT |
| `source_kind` | VARCHAR(32) | 必須 | 収集処理が設定。open_api、odds3t、omura_race、omura_comments、preinspection 等 |
| `source_url` | TEXT | 必須 | HTTP取得に使用したURL（対象日・R番号を含む） |
| `fetched_at_utc` | DATETIME(6) | 必須 | レスポンス本文受信完了時のPython UTC時計 |
| `available_at_utc` | DATETIME(6) | 任意 | 正規化バッチを公開する時にPythonが設定。全行と同一トランザクションで確定。失敗時NULL |
| `raw_path` | VARCHAR(512) COLLATE utf8mb4_bin | 必須 | クローラーが生成する圧縮JSON/HTMLの相対パス |
| `body_sha256` | BINARY(32) | 必須 | 受信本文の圧縮前バイト列からPythonでSHA-256。異なる取得時刻で同一内容もあり得る |

## 02　`stadiums`

**テーブルコメント**　APIコード表・各場の公式水面図・管理者設定｜1場

`PRIMARY KEY (stadium_number)`  
`CHECK (stadium_number BETWEEN 1 AND 24)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `stadium_number` | TINYINT UNSIGNED | 必須 | API v1 codes.md の場番号 1〜24 |
| `name` | VARCHAR(32) | 必須 | 同コード表の場名 |
| `water_type` | VARCHAR(16) | 任意 | 各場の水面特性にある水質を fresh / sea / brackish に変換 |
| `has_tide` | BOOLEAN | 任意 | 各場の水面解説で潮汐の影響を明記した場合に設定。未確認はNULL |
| `latitude` | DECIMAL(9,6) | 任意 | 水面図と地図で確認した競走水面中心の緯度。手動登録、WGS84 |
| `longitude` | DECIMAL(9,6) | 任意 | 同じ地点の経度。手動登録、WGS84 |
| `course_direction_deg` | DECIMAL(5,2) | 任意 | 北向きが確認できる水面図からスタート進行方位を真北0度・時計回りで計測 |
| `course_width_m` | DECIMAL(7,2) | 任意 | 公式水面図のスタートライン位置の幅。位置が不明ならNULL |
| `has_original_exhibition` | BOOLEAN | 任意 | 場公式の独自計測案内を確認して手動設定。非開催時の空欄は判定に使わない |
| `reference_urls` | JSON | 任意 | 管理者が確認した公開資料URLを項目別に記録 |

## 03　`racers`

**テーブルコメント**　Open APIと全国公式の期別成績ファイル｜選手登録番号ごと

`PRIMARY KEY (racer_number)`  
`FOREIGN KEY (profile_fetch_id) REFERENCES source_fetches (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `racer_number` | SMALLINT UNSIGNED | 必須 | Open API E.number、T.number または期別成績の登番 |
| `name` | VARCHAR(80) | 任意 | Open API E.name または期別成績の氏名。最新の表記 |
| `gender_code` | TINYINT UNSIGNED | 任意 | 期別成績の性別コード。1=男、2=女 |
| `birth_date` | DATE | 任意 | 期別成績の年号と生年月日6桁から西暦変換 |
| `height_cm` | SMALLINT UNSIGNED | 任意 | 期別成績の身長cm。最新値 |
| `registration_period` | SMALLINT UNSIGNED | 任意 | 期別成績の養成期。先頭ゼロを除いて整数化 |
| `birthplace_number` | TINYINT UNSIGNED | 任意 | Open API E.birthplace_number。APIの出身地コード |
| `retired_at` | DATE | 任意 | 公式の登録消除告知で日付を確認できる場合のみ手動登録 |
| `retirement_url` | TEXT | 任意 | 登録消除告知の参照URL |
| `profile_fetch_id` | BIGINT UNSIGNED | 任意 | プロフィール補完に使用した期別ファイルの source_fetches.id |

## 04　`meetings`

**テーブルコメント**　全国公式の開催日程・Open API｜場ごとの1開催節

`PRIMARY KEY (id)`  
`UNIQUE (stadium_number, start_date)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `id` | BIGINT UNSIGNED | 必須 | MySQL AUTO_INCREMENT |
| `stadium_number` | TINYINT UNSIGNED | 必須 | 公式場コードまたはAPIのS。stadiums.stadium_number を参照 |
| `start_date` | DATE | 必須 | 公式開催日程の節初日。順延時も識別用の当初初日を保持 |
| `end_date` | DATE | 任意 | 公式開催日程の終了予定日。順延時は最新の案内を反映 |
| `title` | VARCHAR(255) | 任意 | 開催日程の名称。R.title で照合 |
| `grade_number` | TINYINT UNSIGNED | 任意 | Open API R.grade_number。グレードコード |
| `meeting_type` | VARCHAR(40) | 任意 | 公式の開催区分を確認して分類。女子戦・ルーキー等。未判定はNULL |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |

## 05　`motors`

**テーブルコメント**　各場公式の交換告知・機材履歴｜モーターの1使用世代

`PRIMARY KEY (id)`  
`UNIQUE (stadium_number, motor_number, usage_start_date)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (end_fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `id` | BIGINT UNSIGNED | 必須 | MySQL AUTO_INCREMENT |
| `stadium_number` | TINYINT UNSIGNED | 必須 | 公式場コードまたはAPIのS。stadiums.stadium_number を参照 |
| `motor_number` | SMALLINT UNSIGNED | 必須 | 公式のモーター番号。E.motor_number と照合 |
| `usage_start_date` | DATE | 必須 | 場公式の使用開始日または新機材使用開始節の初日。確認できた世代のみ作成 |
| `usage_end_date` | DATE | 任意 | 公式の最終使用日を含む。連続切替が確認できれば次世代開始日の前日 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `end_fetch_id` | BIGINT UNSIGNED | 任意 | 終了日を裏付ける交換告知の source_fetches.id |

## 06　`boats`

**テーブルコメント**　各場公式の交換告知・機材履歴｜ボートの1使用世代

`PRIMARY KEY (id)`  
`UNIQUE (stadium_number, boat_number, usage_start_date)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (end_fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `id` | BIGINT UNSIGNED | 必須 | MySQL AUTO_INCREMENT |
| `stadium_number` | TINYINT UNSIGNED | 必須 | 公式場コードまたはAPIのS。stadiums.stadium_number を参照 |
| `boat_number` | SMALLINT UNSIGNED | 必須 | 公式のボート番号。E.boat_number と照合 |
| `usage_start_date` | DATE | 必須 | 場公式の使用開始日または新機材使用開始節の初日。確認できた世代のみ作成 |
| `usage_end_date` | DATE | 任意 | 公式の最終使用日を含む。連続切替が確認できれば次世代開始日の前日 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `end_fetch_id` | BIGINT UNSIGNED | 任意 | 終了日を裏付ける交換告知の source_fetches.id |

## 07　`races`

**テーブルコメント**　Open APIの日別番組｜開催日・場・R番号

`PRIMARY KEY (id)`  
`UNIQUE (race_date, stadium_number, race_number)`  
`CHECK (race_number BETWEEN 1 AND 12)`  
`FOREIGN KEY (meeting_id) REFERENCES meetings (id)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `id` | BIGINT UNSIGNED | 必須 | MySQL AUTO_INCREMENT |
| `race_date` | DATE | 必須 | Open API R.date。取得対象日と一致することを確認 |
| `stadium_number` | TINYINT UNSIGNED | 必須 | Sを整数化。R.stadium_numberと照合 |
| `race_number` | TINYINT UNSIGNED | 必須 | Nを整数化。R.race_numberと照合 |
| `meeting_id` | BIGINT UNSIGNED | 任意 | 場・開催日・節名を公式日程に照合して meetings.id を設定。一意に特定できるまでNULL |

## 08　`race_entries`

**テーブルコメント**　Open APIの出走表の枠キー｜レースごとに1〜6枠

`PRIMARY KEY (race_id, entry_number)`  
`CHECK (entry_number BETWEEN 1 AND 6)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |

## 09　`race_programs`

**テーブルコメント**　Open APIのレース直下｜レース別番組の各版

`PRIMARY KEY (race_id, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `closed_at_utc` | DATETIME(6) | 任意 | Open API R.closed_at。予定締切をJSTとして読みUTC化。変更時も履歴を残す |
| `grade_number` | TINYINT UNSIGNED | 任意 | Open API R.grade_number。グレードコード |
| `title` | VARCHAR(255) | 任意 | Open API R.title。開催タイトル |
| `subtitle` | VARCHAR(255) | 任意 | Open API R.subtitle。レースの副題 |
| `distance_m` | SMALLINT UNSIGNED | 任意 | Open API R.distance。距離m |
| `day_number` | TINYINT UNSIGNED | 任意 | Open API R.day_number。節の何日目か |
| `day_label` | VARCHAR(32) | 任意 | Open API R.day_number_source。中止・順延を含む原表記 |

## 10　`entry_programs`

**テーブルコメント**　Open APIのracers｜枠別出走表の各版

`PRIMARY KEY (race_id, entry_number, fetch_id)`  
`INDEX (racer_number, race_id)`  
`FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`  
`FOREIGN KEY (motor_id) REFERENCES motors (id)`  
`FOREIGN KEY (boat_id) REFERENCES boats (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `racer_number` | SMALLINT UNSIGNED | 任意 | Open API E.number。選手登録番号 |
| `racer_name` | VARCHAR(80) | 任意 | Open API E.name。選手名 |
| `rank_number` | TINYINT UNSIGNED | 任意 | Open API E.rank_number。級別コード |
| `branch_number` | TINYINT UNSIGNED | 任意 | Open API E.branch_number。支部コード |
| `birthplace_number` | TINYINT UNSIGNED | 任意 | Open API E.birthplace_number。出身地コード |
| `age` | TINYINT UNSIGNED | 任意 | Open API E.age。出走時年齢 |
| `weight_kg` | DECIMAL(5,2) | 任意 | Open API E.weight。出走表体重 |
| `flying_count` | TINYINT UNSIGNED | 任意 | Open API E.flying_count。F数 |
| `late_count` | TINYINT UNSIGNED | 任意 | Open API E.late_count。L数 |
| `average_st` | DECIMAL(5,3) | 任意 | Open API E.average_start_timing。平均ST秒 |
| `national_win_rate` | DECIMAL(5,2) | 任意 | Open API E.national_win_rate。全国勝率（勝点の指標） |
| `local_win_rate` | DECIMAL(5,2) | 任意 | Open API E.local_win_rate。当地勝率 |
| `motor_number` | SMALLINT UNSIGNED | 任意 | Open API E.motor_number。場内のモーター番号 |
| `boat_number` | SMALLINT UNSIGNED | 任意 | Open API E.boat_number。場内のボート番号 |
| `national_top_2_percent` | DECIMAL(5,2) | 任意 | Open API E.national_top_2_percent。百分率で保存（0〜100） |
| `national_top_3_percent` | DECIMAL(5,2) | 任意 | Open API E.national_top_3_percent。百分率で保存（0〜100） |
| `local_top_2_percent` | DECIMAL(5,2) | 任意 | Open API E.local_top_2_percent。百分率で保存（0〜100） |
| `local_top_3_percent` | DECIMAL(5,2) | 任意 | Open API E.local_top_3_percent。百分率で保存（0〜100） |
| `motor_top_2_percent` | DECIMAL(5,2) | 任意 | Open API E.motor_top_2_percent。百分率で保存（0〜100） |
| `motor_top_3_percent` | DECIMAL(5,2) | 任意 | Open API E.motor_top_3_percent。百分率で保存（0〜100） |
| `boat_top_2_percent` | DECIMAL(5,2) | 任意 | Open API E.boat_top_2_percent。百分率で保存（0〜100） |
| `boat_top_3_percent` | DECIMAL(5,2) | 任意 | Open API E.boat_top_3_percent。百分率で保存（0〜100） |
| `motor_id` | BIGINT UNSIGNED | 任意 | 場・motor_number・開催日を motors の使用期間と照合。世代が不確実ならNULL |
| `boat_id` | BIGINT UNSIGNED | 任意 | 場・boat_number・開催日を boats の使用期間と照合。世代が不確実ならNULL |

## 11　`entry_previews`

**テーブルコメント**　Open APIのpreview.racers｜枠別の展示情報

`PRIMARY KEY (race_id, entry_number, fetch_id)`  
`FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `exhibition_course` | TINYINT UNSIGNED | 任意 | Open API P.course_number。展示進入コース |
| `exhibition_st` | DECIMAL(5,3) | 任意 | Open API P.start_timing。展示ST。展示Fは負数 |
| `exhibition_time_sec` | DECIMAL(6,3) | 任意 | Open API P.exhibition_time。全国共通の展示タイム（秒） |
| `weight_kg` | DECIMAL(5,2) | 任意 | Open API P.weight。展示時の当日体重 |
| `weight_adjustment_kg` | DECIMAL(5,2) | 任意 | Open API P.weight_adjustment。調整重量 |
| `tilt_deg` | DECIMAL(4,2) | 任意 | Open API P.tilt_adjustment。チルト角度 |
| `propeller_label` | VARCHAR(16) | 任意 | Open API P.propeller。新品交換表示 |
| `parts` | JSON | 任意 | Open API P.parts。各要素のnumberは部品コード、quantityは個数。配列をそのまま保存 |

## 12　`race_weather`

**テーブルコメント**　Open APIのpreviewとresult｜レース別・時点別気象

`PRIMARY KEY (race_id, phase, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `phase` | VARCHAR(8) | 必須 | 読み込んだJSONブロック名 preview / result |
| `weather_number` | TINYINT UNSIGNED | 任意 | Open API R.{phase}.weather_number。天候コード |
| `wind_speed_mps` | SMALLINT UNSIGNED | 任意 | Open API R.{phase}.wind_speed。風速 |
| `wind_direction_number` | TINYINT UNSIGNED | 任意 | Open API R.{phase}.wind_direction_number。風向コード |
| `wave_height_cm` | SMALLINT UNSIGNED | 任意 | Open API R.{phase}.wave_height。波高 |
| `air_temperature_c` | DECIMAL(5,2) | 任意 | Open API R.{phase}.air_temperature。気温 |
| `water_temperature_c` | DECIMAL(5,2) | 任意 | Open API R.{phase}.water_temperature。水温 |

## 13　`race_conditions`

**テーブルコメント**　全国公式 beforeinfo・information・開催告知｜レースごとの条件更新

`PRIMARY KEY (race_id, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `is_fixed_entry` | BOOLEAN | 任意 | beforeinfoの「進入固定」表示 |
| `has_stabilizer` | BOOLEAN | 任意 | beforeinfoの「安定板使用」表示 |
| `is_shortened` | BOOLEAN | 任意 | 公式の周回短縮の記載で判定。距離はR.distanceで照合 |
| `is_cancelled` | BOOLEAN | 任意 | 全国公式の当該レース中止告知。結果欠損だけでは判定しない |
| `withdrawn_entries` | JSON | 任意 | informationの欠場告知を対象R・登録番号で出走表と照合し枠番号配列化。対象不明はNULL。当該告知以外の項目はNULL |

## 14　`race_results`

**テーブルコメント**　Open APIのresult｜レース結果の各版

`PRIMARY KEY (race_id, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `technique_number` | TINYINT UNSIGNED | 任意 | Open API R.result.technique_number。決まり手コード |
| `remarks` | TEXT | 任意 | Open API R.result.remarks。返還や同着等の備考 |
| `refund_entries` | JSON | 任意 | Open API R.result.refunds。返還艇の枠番配列 |

## 15　`entry_results`

**テーブルコメント**　Open APIのresult.racers｜艇別本番結果

`PRIMARY KEY (race_id, entry_number, fetch_id)`  
`FOREIGN KEY (race_id, fetch_id) REFERENCES race_results (race_id, fetch_id)`  
`FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `racer_number` | SMALLINT UNSIGNED | 任意 | Open API T.number。結果側の登録番号。出走表と照合 |
| `actual_course` | TINYINT UNSIGNED | 任意 | Open API T.course_number。本番進入コース |
| `actual_st` | DECIMAL(5,3) | 任意 | Open API T.start_timing。本番ST |
| `place_code` | TINYINT UNSIGNED | 任意 | Open API T.place_number。1〜6は着順、7以上は事故等のコード |
| `place_label` | VARCHAR(32) | 任意 | Open API T.place_number_source。失格・欠場などの表示原文 |

## 16　`payouts`

**テーブルコメント**　Open APIのresult.payouts｜賭式ごとの払戻1件

`PRIMARY KEY (race_id, fetch_id, bet_type, item_index)`  
`FOREIGN KEY (race_id, fetch_id) REFERENCES race_results (race_id, fetch_id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `bet_type` | VARCHAR(24) | 必須 | Open API R.result.payoutsの辞書キー（trifecta等） |
| `item_index` | SMALLINT UNSIGNED | 必須 | 賭式ごとの配列の添字。Pythonで0始まり |
| `combination` | VARCHAR(16) | 任意 | Open API R.result.payouts[bet_type][item_index].combination。的中組番。順序と区切り文字を保存 |
| `amount_yen` | INT UNSIGNED | 任意 | Open API R.result.payouts[bet_type][item_index].amount。100円あたりの払戻金額 |
| `label` | VARCHAR(64) | 任意 | Open API R.result.payouts[bet_type][item_index].label。金額の代わりに表示される不成立等 |

## 17　`odds_snapshots`

**テーブルコメント**　全国公式オッズ｜1画面の取得1回

`PRIMARY KEY (race_id, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `page_kind` | VARCHAR(16) | 必須 | 公式画面名。既存行は odds3t |
| `scheduled_at_utc` | DATETIME(6) | 任意 | 締切から逆算した予定時刻。手動はNULL |
| `deadline_at_utc` | DATETIME(6) | 任意 | 取得時の公開済み番組の締切予定 |
| `source_updated_at_utc` | DATETIME(6) | 任意 | ODのオッズ更新時刻。開催日＋表示時刻をJSTとしてUTC化。表示がない場合はNULL |
| `is_closing` | BOOLEAN | 任意 | ODで「締切時オッズ」を確認したら1、発売中を確認したら0、判別不能ならNULL |

## 18　`trifecta_odds`

**テーブルコメント**　全国公式 odds3t｜1回の取得内の1組番

`PRIMARY KEY (race_id, fetch_id, first_entry, second_entry, third_entry)`  
`CHECK (first_entry <> second_entry AND second_entry <> third_entry AND first_entry <> third_entry)`  
`FOREIGN KEY (race_id, fetch_id) REFERENCES odds_snapshots (race_id, fetch_id)`  
`FOREIGN KEY (race_id, first_entry) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (race_id, second_entry) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (race_id, third_entry) REFERENCES race_entries (race_id, entry_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `first_entry` | TINYINT UNSIGNED | 必須 | ODの表見出しと行ラベルを展開した1着艇番。3艇は互いに異なる |
| `second_entry` | TINYINT UNSIGNED | 必須 | ODの表見出しと行ラベルを展開した2着艇番。3艇は互いに異なる |
| `third_entry` | TINYINT UNSIGNED | 必須 | ODの表見出しと行ラベルを展開した3着艇番。3艇は互いに異なる |
| `odds` | DECIMAL(10,2) | 任意 | ODの対象組み合わせの倍率。数値以外はNULL |
| `raw_odds` | VARCHAR(40) | 任意 | ODのセルの元表示。欠場・発売なし等の文字を保持 |

## 19　`original_exhibitions`

**テーブルコメント**　各場公式の展示表（大村 OM・三国）｜枠別の独自計測

`PRIMARY KEY (race_id, entry_number, fetch_id)`  
`FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `lap_time_sec` | DECIMAL(6,3) | 任意 | 各場の独自展示表の「一周」欄。大村はOM。非提供・未計測ならNULL |
| `half_lap_time_sec` | DECIMAL(6,3) | 任意 | 三国などの独自展示「半周ラップ」秒。大村ではNULL |
| `turn_time_sec` | DECIMAL(6,3) | 任意 | 各場の独自展示表の「まわり足」欄。大村はOM。非提供・未計測ならNULL |
| `straight_time_sec` | DECIMAL(6,3) | 任意 | 各場の独自展示表の「直線」欄。大村はOM。非提供・未計測ならNULL |
| `exhibition_rating` | DECIMAL(4,1) | 任意 | OM「展示評価」 |
| `rating_max` | TINYINT UNSIGNED | 任意 | 同画面の凡例の満点。大村の確認画面は7。過去年の値に一律適用しない |
| `start_type` | CHAR(1) | 任意 | OMのスロー/ダッシュ表示 S・D |

## 20　`entry_motor_ratings`

**テーブルコメント**　大村公式 OM｜枠別の記者評価

`PRIMARY KEY (race_id, entry_number, fetch_id)`  
`FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` | BIGINT UNSIGNED | 必須 | ページまたはAPIの開催日・場・R番号で races.id を解決 |
| `entry_number` | TINYINT UNSIGNED | 必須 | Open APIの枠キーB、場公式の艇番。進入順に依存しない |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `motor_rating` | VARCHAR(32) | 任意 | OMの「M評価（記者）」。画像なら凡例で意味を確認して対応する表示記号を保存 |
| `acceleration_rating` | VARCHAR(32) | 任意 | OMの「出足」。画像なら凡例で意味を確認して対応する表示記号を保存 |
| `straight_rating` | VARCHAR(32) | 任意 | OMの「伸足」。画像なら凡例で意味を確認して対応する表示記号を保存 |
| `turn_rating` | VARCHAR(32) | 任意 | OMの「回足」。画像なら凡例で意味を確認して対応する表示記号を保存 |

## 21　`racer_comments`

**テーブルコメント**　大村公式 CM・OM｜取得ページ内の1発言

`PRIMARY KEY (fetch_id, item_index)`  
`INDEX (racer_number, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (race_id) REFERENCES races (id)`  
`FOREIGN KEY (meeting_id) REFERENCES meetings (id)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `item_index` | SMALLINT UNSIGNED | 必須 | 取得本文中の発言順にPythonで採番（0始まり） |
| `stadium_number` | TINYINT UNSIGNED | 必須 | CMの取得先設定（大村=24） |
| `racer_number` | SMALLINT UNSIGNED | 必須 | CMの選手リンクの登録番号。OMなら出走表の枠と登録番号を照合 |
| `race_id` | BIGINT UNSIGNED | 任意 | 発言の対象レースがページで特定できる場合のraces.id |
| `published_at_utc` | DATETIME(6) | 任意 | CMの掲載日＋表示時刻。日付・時刻を確定できた場合のみUTC化 |
| `comment_type` | VARCHAR(16) | 必須 | 発言に付く前検・直前・レース後などのラベルを正規化。判別不能はunknown |
| `body` | TEXT | 必須 | CMまたはOMのコメント本文 |
| `meeting_id` | BIGINT UNSIGNED | 任意 | CM・OMの開催節を公式日程と照合した meetings.id |

## 22　`pre_inspections`

**テーブルコメント**　全国公式 rankingmotor｜開催節・選手別の前検記録

`PRIMARY KEY (meeting_id, racer_number, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (meeting_id) REFERENCES meetings (id)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `meeting_id` | BIGINT UNSIGNED | 必須 | 公式日程の場・節初日で meetings.id を解決 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | この観測の取得時に発行した source_fetches.id |
| `racer_number` | SMALLINT UNSIGNED | 必須 | INSの登録番号 |
| `motor_number` | SMALLINT UNSIGNED | 任意 | INSのモーター番号 |
| `boat_number` | SMALLINT UNSIGNED | 任意 | INSのボート番号 |
| `time_sec` | DECIMAL(6,3) | 任意 | INSの前検タイム。順位列はソート基準で変わるのでタイム順位には流用しない |

## 23　`tide_observations`

**テーブルコメント**　気象庁の潮位表・潮位観測資料｜場に割り当てた地点・対象時刻・資料版

`PRIMARY KEY (stadium_number, station_code, tide_kind, target_at_utc, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `stadium_number` | TINYINT UNSIGNED | 必須 | 公式場コードまたはAPIのS。stadiums.stadium_number を参照 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `station_code` | VARCHAR(24) | 必須 | 気象庁の地点記号。場と地点の対応は管理者が水域を確認して登録 |
| `tide_kind` | VARCHAR(16) | 必須 | ファイル種別から predicted（天文潮位）または observed（実測） |
| `target_at_utc` | DATETIME(6) | 必須 | 資料の対象年月日・時刻をUTC化。時刻系は資料の凡例を参照 |
| `height_cm` | DECIMAL(8,2) | 任意 | 毎時潮位のcm値。欠測記号はNULL |
| `datum` | VARCHAR(100) | 任意 | 資料の基準面名または零点の記載。基準面が違う数値は直接比較しない |

## 24　`meeting_standings`

**テーブルコメント**　全国公式 pointrank｜開催節・選手ごとの得点率の各版

`PRIMARY KEY (meeting_id, racer_number, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (meeting_id) REFERENCES meetings (id)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `meeting_id` | BIGINT UNSIGNED | 必須 | 公式日程の場・節初日で meetings.id を解決 |
| `racer_number` | SMALLINT UNSIGNED | 必須 | 公式表の登録番号を racers.racer_number と照合 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `ranking` | SMALLINT UNSIGNED | 任意 | 得点率一覧の順位。数値以外はNULL |
| `score_rate` | DECIMAL(7,3) | 任意 | 節間成績の得点率 |
| `points` | SMALLINT | 任意 | 同表の得点。表示値を整数化 |
| `penalty_points` | SMALLINT | 任意 | 同表の減点。原表の符号を保持 |
| `remarks` | TEXT | 任意 | 同表の備考欄。順位除外等の文字を保持 |

## 25　`racer_period_stats`

**テーブルコメント**　全国公式のレーサー期別成績ファイル｜選手・適用期・取得版

`PRIMARY KEY (racer_number, period_year, period_half, fetch_id)`  
`FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)`  
`FOREIGN KEY (racer_number) REFERENCES racers (racer_number)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `racer_number` | SMALLINT UNSIGNED | 必須 | 公式表の登録番号を racers.racer_number と照合 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 原資料を取得した source_fetches.id |
| `period_year` | SMALLINT UNSIGNED | 必須 | 公式ダウンロードリンクの適用年（西暦） |
| `period_half` | TINYINT UNSIGNED | 必須 | ダウンロードリンクの前期=1、後期=2 |
| `start_date` | DATE | 任意 | 算出期間（自）8桁を日付変換 |
| `end_date` | DATE | 任意 | 算出期間（至）8桁を日付変換 |
| `class_label` | VARCHAR(8) | 任意 | 固定長レコードの級をトリム |
| `win_rate` | DECIMAL(5,2) | 任意 | 勝率4桁を100で割る。0756は7.56 |
| `top2_percent` | DECIMAL(5,2) | 任意 | 複勝率4桁を10で割る。0459は45.9% |
| `starts` | SMALLINT UNSIGNED | 任意 | 出走回数3桁 |
| `average_st` | DECIMAL(5,3) | 任意 | 平均スタートタイミング3桁を100で割る。016は0.16秒 |

## 26　`racer_comment_analyses`

**テーブルコメント**　自前のLLM推論｜発言・モデル版・指示版ごとの解析結果

`PRIMARY KEY (fetch_id, item_index, model_version, prompt_hash)`  
`FOREIGN KEY (fetch_id, item_index) REFERENCES racer_comments (fetch_id, item_index)`

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `fetch_id` | BIGINT UNSIGNED | 必須 | 入力元 racer_comments.fetch_id |
| `item_index` | SMALLINT UNSIGNED | 必須 | 入力元 racer_comments.item_index。fetch_idと合わせ発言を特定 |
| `model_version` | VARCHAR(128) | 必須 | 推論処理が記録するモデル名と固定バージョン |
| `prompt_hash` | BINARY(32) | 必須 | Pythonで指示テンプレートと出力仕様のSHA-256を計算 |
| `acceleration_score` | TINYINT | 任意 | racer_comments.body に対するLLMの出足評価。−2〜2、言及なしはNULL |
| `straight_score` | TINYINT | 任意 | racer_comments.body に対するLLMの伸び評価。−2〜2、言及なしはNULL |
| `turn_score` | TINYINT | 任意 | racer_comments.body に対するLLMの回り足評価。−2〜2、言及なしはNULL |
| `adjustment_planned` | BOOLEAN | 任意 | LLMが整備予定の明示を抽出。判断不能はNULL |
| `analyzed_at_utc` | DATETIME(6) | 必須 | 推論結果が利用可能になったUTC時刻をPythonが記録 |

## 既存表の追加案と取得元の分離

以下の02・09〜16は実装済みの列、17は未適用の設計案。追加列はすべてNULL可。既存行を推測で埋めず、各行の取得元は `source_fetches.source_kind` から解決する。01の取得元に `programs_v3`、`results_v2`、`racelist`、`beforeinfo`、`raceresult`、下記の5画面、`racer_stats`、`meeting_schedule` を使う。日別v1は従来どおり `open_api`。日別アーカイブは `archive`、年別ZIPは `archive_zip`。v1の次にこの順で参照する。ZIPは1取得IDで、35のtargetに各メンバー名、target_dateに開催日を記録する。

| 表 | 追加列とMySQL型 | 取得欄・変換・用途 |
|---|---|---|
| 02 stadiums | `official_name VARCHAR(64)`、`prefecture VARCHAR(16)` | 旧場定義の正式名・所在地を公式場一覧と照合。短名は既存name、2桁コードは場番号をゼロ埋め |
| 09 race_programs | `grade_label VARCHAR(32)`、`is_night BOOLEAN`、`night_basis VARCHAR(32)` | 番組のグレード原表記、当日の夜間開催表示と根拠。明示表示は official、旧版の名称・18時以降の締切による推定は inferred。判別不能はNULL |
| 10 entry_programs | `rank_label`、`branch_label`、`birthplace_label` 各 VARCHAR(32) | APIの各 number_source または出走表の級別・支部・出身地原表記。対応コードが未確定でも保持 |
| 10 entry_programs | `national_first_percent`、`local_first_percent` 各 DECIMAL(6,3) | programs_v3の全国・当地top_1_percentが1着率と確認できた場合のみ使用（%）。勝率の点数と区別 |
| 11 entry_previews | `propeller_changed BOOLEAN`、`parts_changed_count SMALLINT UNSIGNED` | 直前情報の交換表示・交換個数合計。部品名・コード・数量はparts、プロペラ原文はpropeller_label。確認済み交換なしは0 |
| 12 race_weather | `weather_label VARCHAR(32)`、`wind_direction_label VARCHAR(64)`、`relative_wind_direction VARCHAR(32)`、`wind_mapping_version VARCHAR(32)` | 気象欄の天候と方位原文・画像クラス、場別の水面方位による相対風向と変換表の版。未検証の向きは変換しない |
| 13 race_conditions | `race_status VARCHAR(24)`、`status_label VARCHAR(64)` | 番組・公式告知の scheduled / postponed / cancelled 等と原表示。確定状態は14を参照。結果の欠損から中止を推定しない |
| 14 race_results | `result_status VARCHAR(24)`、`technique_label VARCHAR(32)` | 結果欄の finished / cancelled / void 等と決まり手原文。中止・不成立は表示に基づく |
| 15 entry_results | `racer_name VARCHAR(80)`、`accident_info VARCHAR(64)`、`race_time_label VARCHAR(32)`、`race_time_sec DECIMAL(8,3)` | 結果側の氏名・事故区分・走破タイム原文と秒数。例 `1'48"5` → 108.500秒。着順原文はplace_label。事故等で計時なしは秒数NULL |
| 16 payouts | `popularity SMALLINT UNSIGNED` | raceresult 払戻表の人気順位（1以上）。各的中組番と同じ行。未掲載・不成立はNULL、オッズから逆算しない |

### 複数の取得元を読むときの規則

- 09〜16は同じ固定キーのまま取得元別の版を持つ。比較単位に `source_kind` を加え、API→HTML→同内容のAPIでAPIの版を増やさない。09はレース、10・11は枠、12はレースとphase、13は告知項目、14〜16はレースの結果一式で比較する。別ページの値をコピーして1つの取得IDに帰属させない。
- 予測時刻で公開済みに絞った後、取得元内で受信時刻・取得ID降順に選ぶ。番組はv1、racelist、v3の順、展示・展示気象はv1、beforeinfoの順。優先元の未掲載だけを同一レース・同一枠・同一選手の次候補で補い、採用した列の取得IDを返す。0、明示された解除、空配列を欠損扱いしない。選手交代や条件変更をまたいで古い値を混ぜない。
- 結果はv1、raceresult、v2の順に検証済みの親を1件選び、15・16は必ず同じ `(race_id, fetch_id)` で読む。公式の走破タイム・人気は別の公式結果一式を参照し、枠・登録番号・着順、賭式・正規化組番・金額・ラベルの整合を確認できた場合のみ表示時に併記する。取得IDを両方返す。同着の配列添字だけで他版と結合しない。訂正・不一致は自動合成せず再取得対象とする。

## 27　`other_odds`

**テーブルコメント**　全国公式オッズ｜3連単以外の1画面・1賭式・1組番

17は画面単位の親とし、PKと18のFKは維持する。新規親はpage_kindとsource_kindの一致を必須とし、`UNIQUE (race_id, page_kind, scheduled_at_utc)` で予定枠の重複を防ぐ。1画面内の全賭式と親、公開時刻を同時確定する。別画面の成功分は保持する。予定枠を取得済みなら重複起動をスキップする。手動での再取得は予定枠を割り当てず、別の取得IDで記録する。

| 画面 | 正規化したbet_type | 6艇全組発売時 | 格納表・組番例 |
|---|---|---:|---|
| odds3t | trifecta | 120 | 18、着順どおり 2-1-3 |
| odds3f | trio | 20 | 27、昇順 1=2=3 |
| odds2tf | exacta / quinella | 30 / 15 | 27、着順どおり 2-1 / 昇順 1=2 |
| oddsk | quinella_place | 15 | 27、昇順 1=2。旧名 quinellaPlace も受理 |
| oddstf | win / place | 6 / 6 | 27、単一艇番 2 |

`PRIMARY KEY (race_id, fetch_id, bet_type, combination)`、`FOREIGN KEY (race_id, fetch_id) REFERENCES odds_snapshots (race_id, fetch_id)`。賭式と画面の対応、組番の艇数・重複・各艇のrace_entries存在を検査する。18に保存した3連単は27に重複保存しない。

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `race_id` / `fetch_id` | 各 BIGINT UNSIGNED | 必須 | 親のレースIDと画面の取得ID |
| `bet_type` | VARCHAR(24) | 必須 | 表見出しから上記6賭式に限定 |
| `combination` | VARCHAR(16) | 必須 | 表頭と行見出しから作る上記の正規形 |
| `odds` | DECIMAL(10,2) | 任意 | 単一倍率（倍） |
| `minimum_odds` / `maximum_odds` | 各 DECIMAL(10,2) | 任意 | 幅表示の下限・上限（倍）。片方のみは禁止 |
| `raw_odds` | VARCHAR(64) | 任意 | 倍率欄の元表示。欠場・発売停止を保持 |

CHECKで単一値のみ、両端値のみ（下限≦上限）、全数値NULLのいずれかに限定し、負の倍率を拒否する。予測時は画面単位で `is_closing=0` かつ締切前に受信・公開済みの最新親を選ぶ。締切表示不明は使用しない。最終オッズも画面ごとの版を選び、親の取得時刻を画面間で揃えない。

## 28　`racer_stat_snapshots`（追加案）

**テーブルコメント**　艇国データバンク通算成績｜1選手の1回の取得。25の公式期別成績とは別系列。

`PRIMARY KEY (racer_number, fetch_id)`、FKは03のracer_numberと01のid。1ページ1選手のため `UNIQUE (fetch_id)`、検索用 `INDEX (racer_number, as_of_date)`。同月の再取得でも異なる取得IDの履歴を保持する。

| カラム | MySQL型 | NULL制約 | カラムコメント・取得元と変換方法 |
|---|---|---|---|
| `racer_number` | SMALLINT UNSIGNED | 必須 | ページ見出しの登録番号とURLを照合 |
| `fetch_id` | BIGINT UNSIGNED | 必須 | 7表で共通の取得ID。URL、受信・公開時刻、本文ハッシュは01 |
| `as_of_date` | DATE | 必須 | 月次収集の管理基準日（JST、既定は前月末）。サイト上の集計終了日を保証しない |
| `racer_name` | VARCHAR(80) | 任意 | 見出しの氏名原表記 |
| `source_updated_at_utc` | DATETIME(6) | 任意 | 最終データ更新の表示日時をJSTからUTCへ変換 |
| `content_hash` | BINARY(32) | 必須 | 取得メタデータを除く正規化7表と選手情報をキー順・行順固定のUTF-8 JSONにしてSHA-256 |

29〜33はすべて `racer_number SMALLINT UNSIGNED` と `fetch_id BIGINT UNSIGNED` が必須。両列で28を参照し、以下の区分キーを加えて各表のPKとする。観測値は未掲載ならNULL、確認した0は0。件数は INT UNSIGNED、割合は DECIMAL(6,3) の百分率。各表の見出しと対応列をMySQL COMMENTに記す。

| 共通の列群 | 列と取得元 |
|---|---|
| 出走・連対 | 出走数 `race_count`、1着数 `first_count`、1着率 `first_place_rate`、2・3連対率 `top_2_rate`、`top_3_rate` |
| 優出・優勝 | 優出数 `final_count`、優勝数 `championship_count` |
| 節・勝率 | 出場節数 `event_count`、表示勝率 `ability_index DECIMAL(6,3)`（点） |
| スタート | 平均ST `average_start_timing DECIMAL(5,3)`（秒）、平均ST順 `average_start_rank DECIMAL(5,3)`（順位） |

## 29　`racer_grade_stats`（追加案）

グレード別成績とグレード別着順を区分で結合。区分キー `grade VARCHAR(16)` 必須、sg / g1 / g2 / g3 / general / total の6区分。上記4列群に加え、2〜6着数 `second_count`、`third_count`、`fourth_count`、`fifth_count`、`sixth_count`、事故別件数 `disqualification_s0_count`、`disqualification_s1_count`、`disqualification_s2_count`、`flying_count`、`late_l0_count`、`late_l1_count`、`absence_k0_count`、`absence_k1_count` を保持する。

## 30　`racer_lane_stats`（追加案）

艇番別成績と艇番別進入コースを枠番で結合。区分キー `lane_number TINYINT UNSIGNED` 必須、CHECK 1〜6。出走・連対と優出・優勝に、進入別件数 `course_1_count`、`course_2_count`、`course_3_count`、`course_4_count`、`course_5_count`、`course_6_count`、`other_course_count` を追加する。

## 31　`racer_course_stats`（追加案）

コース別成績。区分キー `course_number TINYINT UNSIGNED` 必須、CHECK 1〜6。出走・連対とスタートに、2着数 `second_count`、3着数 `third_count` を追加する。旧版のコース別成績パーサーでは2・3着数を読んでいないため、実数の表示がなければNULLとし、丸められた率から逆算しない。

## 32　`racer_course_winning_methods`（追加案）

コース別決まり手。区分キーは31と同型の `course_number` と `winning_method VARCHAR(24)`（ともに必須）。選手・取得ID・コースの3列で31も参照する。逃げ、差し、まくり、まくり差し、抜き、恵まれを順に escape / sashi / makuri / makuri_sashi / nuki / megumare に対応させる。勝数 `win_count`、対出走数の勝率 `win_rate`、対1着数の構成率 `composition_rate` を保存。比率は100倍後に小数第3位まで四捨五入し、分母0ならNULL。

## 33　`racer_venue_stats`（追加案）

場別成績。区分キー `stadium_number TINYINT UNSIGNED` 必須、02へのFK。場名の「びわ湖」「琵琶湖」を「びわこ」に統一する。出走・連対、優出・優勝、節・勝率、スタートのうち平均STを保存する。平均ST順はこの表の対象外。

## 34　`meeting_versions`（追加案）

公式日程・racelistの節名、グレード、開催期間、夜間開催の公表履歴。PKは `(meeting_id, fetch_id)`、各 BIGINT UNSIGNED 必須で04・01へのFK。04と同型の `end_date`、`title`、`grade_number`、`meeting_type`、09追加案と同型の `grade_label`、`is_night`、`night_basis` はすべて任意。初日は04の固定キーを使う。節が特定できるまで07のmeeting_idはNULLとし、当時の節情報は公開済みの34から選ぶ。日別の夜間判定は09で保持し、1日の判定だけで節全体を確定しない。

## 35　`collection_attempts`

旧取得ログと選手成績の失敗記録を集約する。HTTP応答がない失敗も記録し、観測のロールバック後も残す。PKは `id BIGINT UNSIGNED AUTO_INCREMENT`。再試行は別行。状態は観測の公開可否を決める根拠に使わない。

| 列 | 型・NULL制約 | 内容 |
|---|---|---|
| `source_kind`、`target`、`status` | VARCHAR(32)、VARCHAR(128)、VARCHAR(24) 必須 | 取得元、処理対象、pending / success / no_event / failed / skipped |
| `target_date`、`stadium_number`、`race_number`、`racer_number` | DATE、TINYINT UNSIGNED、TINYINT UNSIGNED、SMALLINT UNSIGNED 任意 | 開催日または月次基準日、場・R・登録番号。未登録の対象も記録 |
| `fetch_id`、`source_url` | BIGINT UNSIGNED（01へのFK）、TEXT 任意 | 取得ID、試行URL。本文パス・ハッシュ・受信時刻は01から参照 |
| `started_at_utc`、`finished_at_utc` | DATETIME(6) 開始必須、終了任意 | 試行の実時刻 |
| `http_status`、`response_size_bytes`、`error_message` | SMALLINT UNSIGNED、BIGINT UNSIGNED、TEXT 任意 | HTTPコード、圧縮前バイト数、秘密情報を除いた失敗理由 |

## 取り込みと予測時点の再現

1. クローラーは取得単位で原文を圧縮保存し、source_fetchesに記録する。1回の日別API取得に含まれる全レースは同じfetch_idを参照する。過去ファイルを初めて取得した場合、取得時刻には実際の受信時刻を使う。
2. レース・枠の固定キーをupsertし、観測表へ挿入する。10分ごとに過去レースのデータを繰り返し保存しないよう、番組・展示・結果ごとに直前の観測と比較し、変化した単位だけ追記する。払戻・オッズなどの子行集合は親の観測単位で一括保存する。未発表の空ブロックから結果行を生成しない。
3. 同じ原文の再処理は元のfetch_idで行う。パース失敗時は対象バッチをロールバックし、available_at_utcを確定しない。無効なページ・別日へのリダイレクト・艇番不一致は異常として扱う。値の欠落、未計測、欠場は元データで区別し、数値0で補完しない。
4. 締切5分前の検証では、その時点までに利用できた観測を表・レース・艇ごとに選ぶ。available_at_utc ≤ 予測時刻を条件に、fetched_at_utc降順、fetch_id降順で最新を採用する。対象レースの結果・本番気象・払戻・締切時オッズは入力から除く。後日取得したAPIの最終JSONしかない過去レースは、当時の公開時刻が確認できない履歴として評価を分ける。
5. 公式オッズの締切時表示と実際の精算は別時点。収益の評価は結果の払戻・返還を使う。オッズを買い目判断に使う場合は予測時点の観測を使う。
6. モーター・ボート番号は場・交換世代で再利用される。世代の公式な使用開始情報を取るまでは、同番号で年度をまたぐ機力集計をしない。独自展示も場ごとに計測区間が異なるため、同一レース内の順位や平均との差から利用する。

## 実装時の確認例

- 同一レースで1号艇が展示2コース、本番3コースなら、枠1のまま各テーブルのコースに2と3を記録する。
- 条件告知が別ページから届く場合は、項目ごとに有効な最新の非NULL観測を採る。解除は明示された0または空配列で表す。締切変更は当時把握していた締切から判定する。
- 6艇全組発売で3連単は1取得120行。締切10分前と5分前で親2行・明細240行。同じfetch_idの再実行時は追加0行。未取得の時点を締切時オッズで補わない。
- レース結果は同着時に同じ賭式の複数明細を保持する。結果・着順・払戻は同じ版として再収集する。返還艇と不成立のラベルを確認して精算する。
- 潮位実測は対象時刻と利用可能時刻の双方が予測以前であることを確認する。LLMの解析結果は入力発言の利用可能時刻と解析完了時刻の双方を確認する。

## 既存DBへの適用順

1. 新規用 `schema/boatrace.sql` と既存用 `schema/migrations/` の差分を同時に実装する。既存の01〜26と公開時刻を保持し、Phase 4で02・09〜16の追加列と35、Phase 5で17の追加列と27、Phase 6で34・28〜33を親から順に追加する。17の既存行は01で確認できた画面だけpage_kindを設定し、予定時刻は捏造しない。
2. 旧行の意味を変えず、APIの既存キー・18の参照制約と新列の読書きを専用MySQLで検証する。移行前後で件数、孤立行、重複、過去の予測時点での抽出結果を比較する。旧DBから移す場合も原文の出所と時刻が不明な行は検証資料に限る。
3. 新規取得元は読取側の取得元別選択と事前入力の除外条件を導入してから公開する。切り戻し時は新規ジョブを止め、既存API系列だけを参照する。旧版の観測や追加列を削除しない。
