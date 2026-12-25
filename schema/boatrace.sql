-- MySQL 8.0.16+ / 新規スキーマを選択してから実行。テーブルの作成順は外部キーの依存順。

SET NAMES utf8mb4;

CREATE TABLE `source_fetches` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `source_kind` VARCHAR(32) NOT NULL COMMENT '収集処理が設定。open_api、odds3t、omura_race、omura_comments、preinspection 等',
  `source_url` TEXT NOT NULL COMMENT 'HTTP取得に使用したURL（対象日・R番号を含む）',
  `fetched_at_utc` DATETIME(6) NOT NULL COMMENT 'レスポンス本文受信完了時のPython UTC時計',
  `available_at_utc` DATETIME(6) NULL COMMENT '正規化バッチを公開する時にPythonが設定。全行と同一トランザクションで確定。失敗時NULL',
  `raw_path` VARCHAR(512) COLLATE utf8mb4_bin NOT NULL COMMENT 'クローラーが生成する圧縮JSON/HTMLの相対パス',
  `body_sha256` BINARY(32) NOT NULL COMMENT '受信本文の圧縮前バイト列からPythonでSHA-256。異なる取得時刻で同一内容もあり得る',
  PRIMARY KEY (id),
  UNIQUE KEY uq_source_fetches_raw_path (raw_path),
  INDEX (source_kind, fetched_at_utc)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='クローラーのHTTP応答・保存処理｜取得1回';

CREATE TABLE `stadiums` (
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT 'API v1 codes.md の場番号 1〜24',
  `name` VARCHAR(32) NOT NULL COMMENT '同コード表の場名',
  `water_type` VARCHAR(16) NULL COMMENT '各場の水面特性にある水質を fresh / sea / brackish に変換',
  `has_tide` BOOLEAN NULL COMMENT '各場の水面解説で潮汐の影響を明記した場合に設定。未確認はNULL',
  `latitude` DECIMAL(9,6) NULL COMMENT '水面図と地図で確認した競走水面中心の緯度。手動登録、WGS84',
  `longitude` DECIMAL(9,6) NULL COMMENT '同じ地点の経度。手動登録、WGS84',
  `course_direction_deg` DECIMAL(5,2) NULL COMMENT '北向きが確認できる水面図からスタート進行方位を真北0度・時計回りで計測',
  `course_width_m` DECIMAL(7,2) NULL COMMENT '公式水面図のスタートライン位置の幅。位置が不明ならNULL',
  `has_original_exhibition` BOOLEAN NULL COMMENT '場公式の独自計測案内を確認して手動設定。非開催時の空欄は判定に使わない',
  `reference_urls` JSON NULL COMMENT '管理者が確認した公開資料URLを項目別に記録',
  `official_name` VARCHAR(64) NULL COMMENT '公式場一覧の正式名称',
  `prefecture` VARCHAR(16) NULL COMMENT '公式場一覧の所在地の都道府県',
  PRIMARY KEY (stadium_number),
  CHECK (stadium_number BETWEEN 1 AND 24)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='APIコード表・各場の公式水面図・管理者設定｜1場';

CREATE TABLE `racers` (
  `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT 'Open API E.number、T.number または期別成績の登番',
  `name` VARCHAR(80) NULL COMMENT 'Open API E.name または期別成績の氏名。最新の表記',
  `gender_code` TINYINT UNSIGNED NULL COMMENT '期別成績の性別コード。1=男、2=女',
  `birth_date` DATE NULL COMMENT '期別成績の年号と生年月日6桁から西暦変換',
  `height_cm` SMALLINT UNSIGNED NULL COMMENT '期別成績の身長cm。最新値',
  `registration_period` SMALLINT UNSIGNED NULL COMMENT '期別成績の養成期。先頭ゼロを除いて整数化',
  `birthplace_number` TINYINT UNSIGNED NULL COMMENT 'Open API E.birthplace_number。APIの出身地コード',
  `retired_at` DATE NULL COMMENT '公式の登録消除告知で日付を確認できる場合のみ手動登録',
  `retirement_url` TEXT NULL COMMENT '登録消除告知の参照URL',
  `profile_fetch_id` BIGINT UNSIGNED NULL COMMENT 'プロフィール補完に使用した期別ファイルの source_fetches.id',
  PRIMARY KEY (racer_number),
  FOREIGN KEY (profile_fetch_id) REFERENCES source_fetches (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIと全国公式の期別成績ファイル｜選手登録番号ごと';

CREATE TABLE `meetings` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '公式場コードまたはAPIのS。stadiums.stadium_number を参照',
  `start_date` DATE NOT NULL COMMENT '公式開催日程の節初日。順延時も識別用の当初初日を保持',
  `end_date` DATE NULL COMMENT '公式開催日程の終了予定日。順延時は最新の案内を反映',
  `title` VARCHAR(255) NULL COMMENT '開催日程の名称。R.title で照合',
  `grade_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.grade_number。グレードコード',
  `meeting_type` VARCHAR(40) NULL COMMENT '公式の開催区分を確認して分類。女子戦・ルーキー等。未判定はNULL',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  PRIMARY KEY (id),
  UNIQUE (stadium_number, start_date),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式の開催日程・Open API｜場ごとの1開催節';

CREATE TABLE `motors` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '公式場コードまたはAPIのS。stadiums.stadium_number を参照',
  `motor_number` SMALLINT UNSIGNED NOT NULL COMMENT '公式のモーター番号。E.motor_number と照合',
  `usage_start_date` DATE NOT NULL COMMENT '場公式の使用開始日または新機材使用開始節の初日。確認できた世代のみ作成',
  `usage_end_date` DATE NULL COMMENT '公式の最終使用日を含む。連続切替が確認できれば次世代開始日の前日',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `end_fetch_id` BIGINT UNSIGNED NULL COMMENT '終了日を裏付ける交換告知の source_fetches.id',
  `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村の展望または浜名湖・蒲郡・常滑・津・尼崎・下関・若松・芦屋の機材一覧で使用開始を確認した source_fetches.id。旧行はNULL',
  CONSTRAINT fk_motors_notice FOREIGN KEY (notice_fetch_id) REFERENCES source_fetches (id),
  PRIMARY KEY (id),
  UNIQUE (stadium_number, motor_number, usage_start_date),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (end_fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='各場公式の交換告知・機材履歴｜モーターの1使用世代';

CREATE TABLE `boats` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '公式場コードまたはAPIのS。stadiums.stadium_number を参照',
  `boat_number` SMALLINT UNSIGNED NOT NULL COMMENT '公式のボート番号。E.boat_number と照合',
  `usage_start_date` DATE NOT NULL COMMENT '場公式の使用開始日または新機材使用開始節の初日。確認できた世代のみ作成',
  `usage_end_date` DATE NULL COMMENT '公式の最終使用日を含む。連続切替が確認できれば次世代開始日の前日',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `end_fetch_id` BIGINT UNSIGNED NULL COMMENT '終了日を裏付ける交換告知の source_fetches.id',
  `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村の展望または浜名湖・蒲郡・常滑・津・尼崎・下関・若松・芦屋の機材一覧で使用開始を確認した source_fetches.id。旧行はNULL',
  CONSTRAINT fk_boats_notice FOREIGN KEY (notice_fetch_id) REFERENCES source_fetches (id),
  PRIMARY KEY (id),
  UNIQUE (stadium_number, boat_number, usage_start_date),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (end_fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='各場公式の交換告知・機材履歴｜ボートの1使用世代';

CREATE TABLE `races` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `race_date` DATE NOT NULL COMMENT 'Open API R.date。取得対象日と一致することを確認',
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT 'Sを整数化。R.stadium_numberと照合',
  `race_number` TINYINT UNSIGNED NOT NULL COMMENT 'Nを整数化。R.race_numberと照合',
  `meeting_id` BIGINT UNSIGNED NULL COMMENT '場・開催日・節名を公式日程に照合して meetings.id を設定。一意に特定できるまでNULL',
  PRIMARY KEY (id),
  UNIQUE (race_date, stadium_number, race_number),
  CHECK (race_number BETWEEN 1 AND 12),
  FOREIGN KEY (meeting_id) REFERENCES meetings (id),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIの日別番組｜開催日・場・R番号';

CREATE TABLE `race_entries` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  PRIMARY KEY (race_id, entry_number),
  CHECK (entry_number BETWEEN 1 AND 6),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIの出走表の枠キー｜レースごとに1〜6枠';

CREATE TABLE `race_programs` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `closed_at_utc` DATETIME(6) NULL COMMENT 'Open API R.closed_at。予定締切をJSTとして読みUTC化。変更時も履歴を残す',
  `grade_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.grade_number。グレードコード',
  `title` VARCHAR(255) NULL COMMENT 'Open API R.title。開催タイトル',
  `subtitle` VARCHAR(255) NULL COMMENT 'Open API R.subtitle。レースの副題',
  `distance_m` SMALLINT UNSIGNED NULL COMMENT 'Open API R.distance。距離m',
  `day_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.day_number。節の何日目か',
  `day_label` VARCHAR(32) NULL COMMENT 'Open API R.day_number_source。中止・順延を含む原表記',
  `grade_label` VARCHAR(32) NULL COMMENT 'Open API R.grade_number_source または programs_v3 grade_label',
  `is_night` BOOLEAN NULL COMMENT '出走表の夜間開催表示または名称・18時以降のJST締切から推定',
  `night_basis` VARCHAR(32) NULL COMMENT '夜間判定の根拠 official / inferred',
  PRIMARY KEY (race_id, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのレース直下｜レース別番組の各版';

CREATE TABLE `entry_programs` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `racer_number` SMALLINT UNSIGNED NULL COMMENT 'Open API E.number。選手登録番号',
  `racer_name` VARCHAR(80) NULL COMMENT 'Open API E.name。選手名',
  `rank_number` TINYINT UNSIGNED NULL COMMENT 'Open API E.rank_number。級別コード',
  `branch_number` TINYINT UNSIGNED NULL COMMENT 'Open API E.branch_number。支部コード',
  `birthplace_number` TINYINT UNSIGNED NULL COMMENT 'Open API E.birthplace_number。出身地コード',
  `age` TINYINT UNSIGNED NULL COMMENT 'Open API E.age。出走時年齢',
  `weight_kg` DECIMAL(5,2) NULL COMMENT 'Open API E.weight。出走表体重',
  `flying_count` TINYINT UNSIGNED NULL COMMENT 'Open API E.flying_count。F数',
  `late_count` TINYINT UNSIGNED NULL COMMENT 'Open API E.late_count。L数',
  `average_st` DECIMAL(5,3) NULL COMMENT 'Open API E.average_start_timing。平均ST秒',
  `national_win_rate` DECIMAL(5,2) NULL COMMENT 'Open API E.national_win_rate。全国勝率（勝点の指標）',
  `local_win_rate` DECIMAL(5,2) NULL COMMENT 'Open API E.local_win_rate。当地勝率',
  `motor_number` SMALLINT UNSIGNED NULL COMMENT 'Open API E.motor_number。場内のモーター番号',
  `boat_number` SMALLINT UNSIGNED NULL COMMENT 'Open API E.boat_number。場内のボート番号',
  `national_top_2_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.national_top_2_percent。百分率で保存（0〜100）',
  `national_top_3_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.national_top_3_percent。百分率で保存（0〜100）',
  `local_top_2_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.local_top_2_percent。百分率で保存（0〜100）',
  `local_top_3_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.local_top_3_percent。百分率で保存（0〜100）',
  `motor_top_2_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.motor_top_2_percent。百分率で保存（0〜100）',
  `motor_top_3_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.motor_top_3_percent。百分率で保存（0〜100）',
  `boat_top_2_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.boat_top_2_percent。百分率で保存（0〜100）',
  `boat_top_3_percent` DECIMAL(5,2) NULL COMMENT 'Open API E.boat_top_3_percent。百分率で保存（0〜100）',
  `motor_id` BIGINT UNSIGNED NULL COMMENT '場・motor_number・開催日を motors の使用期間と照合。世代が不確実ならNULL',
  `boat_id` BIGINT UNSIGNED NULL COMMENT '場・boat_number・開催日を boats の使用期間と照合。世代が不確実ならNULL',
  `rank_label` VARCHAR(32) NULL COMMENT 'Open API E.rank_number_source',
  `branch_label` VARCHAR(32) NULL COMMENT 'Open API E.branch_number_source',
  `birthplace_label` VARCHAR(32) NULL COMMENT 'Open API E.birthplace_number_source',
  `national_first_percent` DECIMAL(6,3) NULL COMMENT '番組の全国1着率（%）。勝率は対象外',
  `local_first_percent` DECIMAL(6,3) NULL COMMENT '番組の当地1着率（%）。勝率は対象外',
  PRIMARY KEY (race_id, entry_number, fetch_id),
  INDEX (racer_number, race_id),
  FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number),
  FOREIGN KEY (motor_id) REFERENCES motors (id),
  FOREIGN KEY (boat_id) REFERENCES boats (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのracers｜枠別出走表の各版';

CREATE TABLE `entry_previews` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `exhibition_course` TINYINT UNSIGNED NULL COMMENT 'Open API P.course_number。展示進入コース',
  `exhibition_st` DECIMAL(5,3) NULL COMMENT 'Open API P.start_timing。展示ST。展示Fは負数',
  `exhibition_time_sec` DECIMAL(6,3) NULL COMMENT 'Open API P.exhibition_time。全国共通の展示タイム（秒）',
  `weight_kg` DECIMAL(5,2) NULL COMMENT 'Open API P.weight。展示時の当日体重',
  `weight_adjustment_kg` DECIMAL(5,2) NULL COMMENT 'Open API P.weight_adjustment。調整重量',
  `tilt_deg` DECIMAL(4,2) NULL COMMENT 'Open API P.tilt_adjustment。チルト角度',
  `propeller_label` VARCHAR(16) NULL COMMENT 'Open API P.propeller。新品交換表示',
  `parts` JSON NULL COMMENT 'Open API P.parts。各要素のnumberは部品コード、quantityは個数。配列をそのまま保存',
  `propeller_changed` BOOLEAN NULL COMMENT '直前情報のプロペラ交換表示',
  `parts_changed_count` SMALLINT UNSIGNED NULL COMMENT 'Open API P.parts の quantity 合計（個）',
  PRIMARY KEY (race_id, entry_number, fetch_id),
  FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのpreview.racers｜枠別の展示情報';

CREATE TABLE `race_weather` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `phase` VARCHAR(8) NOT NULL COMMENT '読み込んだJSONブロック名 preview / result',
  `weather_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.{phase}.weather_number。天候コード',
  `wind_speed_mps` SMALLINT UNSIGNED NULL COMMENT 'Open API R.{phase}.wind_speed。風速',
  `wind_direction_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.{phase}.wind_direction_number。風向コード',
  `wave_height_cm` SMALLINT UNSIGNED NULL COMMENT 'Open API R.{phase}.wave_height。波高',
  `air_temperature_c` DECIMAL(5,2) NULL COMMENT 'Open API R.{phase}.air_temperature。気温',
  `water_temperature_c` DECIMAL(5,2) NULL COMMENT 'Open API R.{phase}.water_temperature。水温',
  `weather_label` VARCHAR(32) NULL COMMENT 'Open API preview/result.weather_number_source',
  `wind_direction_label` VARCHAR(64) NULL COMMENT 'Open API preview/result.wind_direction_number_source または公式風向画像',
  `relative_wind_direction` VARCHAR(32) NULL COMMENT 'Open API v1風向コードまたは公式is-wind番号をスタートライン基準で分類',
  `wind_mapping_version` VARCHAR(32) NULL COMMENT '相対風向の変換表の版',
  PRIMARY KEY (race_id, phase, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのpreviewとresult｜レース別・時点別気象';

CREATE TABLE `race_conditions` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `is_fixed_entry` BOOLEAN NULL COMMENT 'beforeinfoの「進入固定」表示',
  `has_stabilizer` BOOLEAN NULL COMMENT 'beforeinfoの「安定板使用」表示',
  `is_shortened` BOOLEAN NULL COMMENT '公式の周回短縮の記載で判定。距離はR.distanceで照合',
  `is_cancelled` BOOLEAN NULL COMMENT '全国公式の当該レース中止告知。結果欠損だけでは判定しない',
  `withdrawn_entries` JSON NULL COMMENT 'informationの欠場告知を対象R・登録番号で出走表と照合し枠番号配列化。対象不明はNULL。当該告知以外の項目はNULL',
  `race_status` VARCHAR(24) NULL COMMENT '公式告知に基づく開催状態',
  `status_label` VARCHAR(64) NULL COMMENT '公式告知の原表記',
  PRIMARY KEY (race_id, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式 beforeinfo・information・開催告知｜レースごとの条件更新';

CREATE TABLE `race_results` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `technique_number` TINYINT UNSIGNED NULL COMMENT 'Open API R.result.technique_number。決まり手コード',
  `remarks` TEXT NULL COMMENT 'Open API R.result.remarks。返還や同着等の備考',
  `refund_entries` JSON NULL COMMENT 'Open API R.result.refunds。返還艇の枠番配列',
  `result_status` VARCHAR(24) NULL COMMENT '結果欄の確定・中止・不成立区分',
  `technique_label` VARCHAR(32) NULL COMMENT 'Open API R.result.technique_number_source',
  PRIMARY KEY (race_id, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのresult｜レース結果の各版';

CREATE TABLE `entry_results` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `racer_number` SMALLINT UNSIGNED NULL COMMENT 'Open API T.number。結果側の登録番号。出走表と照合',
  `actual_course` TINYINT UNSIGNED NULL COMMENT 'Open API T.course_number。本番進入コース',
  `actual_st` DECIMAL(5,3) NULL COMMENT 'Open API T.start_timing。本番ST',
  `place_code` TINYINT UNSIGNED NULL COMMENT 'Open API T.place_number。1〜6は着順、7以上は事故等のコード',
  `place_label` VARCHAR(32) NULL COMMENT 'Open API T.place_number_source。失格・欠場などの表示原文',
  `racer_name` VARCHAR(80) NULL COMMENT 'Open API T.name または結果欄の氏名',
  `accident_info` VARCHAR(64) NULL COMMENT '結果欄の事故区分',
  `race_time_label` VARCHAR(32) NULL COMMENT 'raceresult 走破タイム欄の原文',
  `race_time_sec` DECIMAL(8,3) NULL COMMENT 'raceresult 走破タイムの分を60倍し秒に加算（秒）',
  PRIMARY KEY (race_id, entry_number, fetch_id),
  FOREIGN KEY (race_id, fetch_id) REFERENCES race_results (race_id, fetch_id),
  FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのresult.racers｜艇別本番結果';

CREATE TABLE `payouts` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `bet_type` VARCHAR(24) NOT NULL COMMENT 'Open API R.result.payoutsの辞書キー（trifecta等）',
  `item_index` SMALLINT UNSIGNED NOT NULL COMMENT '賭式ごとの配列の添字。Pythonで0始まり',
  `combination` VARCHAR(16) NULL COMMENT 'Open API R.result.payouts[bet_type][item_index].combination。的中組番。順序と区切り文字を保存',
  `amount_yen` INT UNSIGNED NULL COMMENT 'Open API R.result.payouts[bet_type][item_index].amount。100円あたりの払戻金額',
  `label` VARCHAR(64) NULL COMMENT 'Open API R.result.payouts[bet_type][item_index].label。金額の代わりに表示される不成立等',
  `popularity` SMALLINT UNSIGNED NULL COMMENT 'raceresult 払戻表の人気順位（位）',
  PRIMARY KEY (race_id, fetch_id, bet_type, item_index),
  FOREIGN KEY (race_id, fetch_id) REFERENCES race_results (race_id, fetch_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Open APIのresult.payouts｜賭式ごとの払戻1件';

CREATE TABLE `odds_snapshots` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `source_updated_at_utc` DATETIME(6) NULL COMMENT 'ODのオッズ更新時刻。開催日＋表示時刻をJSTとしてUTC化。表示がない場合はNULL',
  `is_closing` BOOLEAN NULL COMMENT 'ODで「締切時オッズ」を確認したら1、発売中を確認したら0、判別不能ならNULL',
  page_kind VARCHAR(16) NOT NULL DEFAULT 'odds3t' COMMENT '全国公式URLの画面名。旧行は3連単',
  scheduled_at_utc DATETIME(6) NULL COMMENT '番組の締切から逆算した取得予定UTC。手動はNULL',
  deadline_at_utc DATETIME(6) NULL COMMENT '取得時の公開済み番組の締切予定UTC',
  UNIQUE KEY uq_odds_slot (race_id, page_kind, scheduled_at_utc),
  CHECK (page_kind IN ('odds3t','odds3f','odds2tf','oddsk','oddstf')),
  CHECK (scheduled_at_utc IS NULL OR (deadline_at_utc IS NOT NULL AND scheduled_at_utc < deadline_at_utc)),
  PRIMARY KEY (race_id, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式オッズ｜1画面の取得1回';

CREATE TABLE `other_odds` (
  race_id BIGINT UNSIGNED NOT NULL COMMENT '全国公式の日・場・Rに対応するraces.id',
  fetch_id BIGINT UNSIGNED NOT NULL COMMENT '画面の取得に対応するsource_fetches.id',
  bet_type VARCHAR(24) NOT NULL COMMENT '全国公式オッズ表の賭式見出しを英字化',
  combination VARCHAR(16) NOT NULL COMMENT '表頭・行の艇番。単艇、着順はハイフン、順不同は昇順で等号区切り',
  odds DECIMAL(10,2) NULL COMMENT '全国公式の単一倍率（倍）',
  minimum_odds DECIMAL(10,2) NULL COMMENT '全国公式の幅表示下限（倍）',
  maximum_odds DECIMAL(10,2) NULL COMMENT '全国公式の幅表示上限（倍）',
  raw_odds VARCHAR(64) NULL COMMENT '全国公式の倍率欄の元表示。欠場・発売停止を含む',
  PRIMARY KEY (race_id, fetch_id, bet_type, combination),
  FOREIGN KEY (race_id, fetch_id) REFERENCES odds_snapshots (race_id, fetch_id),
  CHECK (bet_type IN ('trio','exacta','quinella','quinella_place','win','place')),
  CHECK ((minimum_odds IS NULL AND maximum_odds IS NULL AND (odds IS NULL OR odds >= 0))
      OR (odds IS NULL AND minimum_odds IS NOT NULL AND maximum_odds IS NOT NULL
          AND minimum_odds >= 0 AND maximum_odds >= minimum_odds))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式オッズ｜3連単以外の1画面・1賭式・1組番';

CREATE TABLE `trifecta_odds` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `first_entry` TINYINT UNSIGNED NOT NULL COMMENT 'ODの表見出しと行ラベルを展開した1着艇番。3艇は互いに異なる',
  `second_entry` TINYINT UNSIGNED NOT NULL COMMENT 'ODの表見出しと行ラベルを展開した2着艇番。3艇は互いに異なる',
  `third_entry` TINYINT UNSIGNED NOT NULL COMMENT 'ODの表見出しと行ラベルを展開した3着艇番。3艇は互いに異なる',
  `odds` DECIMAL(10,2) NULL COMMENT 'ODの対象組み合わせの倍率。数値以外はNULL',
  `raw_odds` VARCHAR(40) NULL COMMENT 'ODのセルの元表示。欠場・発売なし等の文字を保持',
  PRIMARY KEY (race_id, fetch_id, first_entry, second_entry, third_entry),
  CHECK (first_entry <> second_entry AND second_entry <> third_entry AND first_entry <> third_entry),
  FOREIGN KEY (race_id, fetch_id) REFERENCES odds_snapshots (race_id, fetch_id),
  FOREIGN KEY (race_id, first_entry) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (race_id, second_entry) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (race_id, third_entry) REFERENCES race_entries (race_id, entry_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式 odds3t｜1回の取得内の1組番';

CREATE TABLE `original_exhibitions` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `lap_time_sec` DECIMAL(6,3) NULL COMMENT '各場の独自展示表の「一周」欄。大村はOM。非提供・未計測ならNULL',
  `half_lap_time_sec` DECIMAL(6,3) NULL COMMENT '桐生の独自展示「半周」秒。大村ではNULL',
  `turn_time_sec` DECIMAL(6,3) NULL COMMENT '各場の独自展示表の「まわり足」欄。大村はOM。非提供・未計測ならNULL',
  `straight_time_sec` DECIMAL(6,3) NULL COMMENT '各場の独自展示表の「直線」欄。大村はOM。非提供・未計測ならNULL',
  `exhibition_rating` DECIMAL(4,1) NULL COMMENT '唐津の展示タイム・OM「展示評価」',
  `exhibition_rating_mark` VARCHAR(8) NULL COMMENT '鳴門の直前情報の展示評価（英字）、江戸川公式 直前情報の展示評価画像の記号（◎○△×）',
  `rating_max` TINYINT UNSIGNED NULL COMMENT '同画面の凡例の満点。唐津は5、大村の確認画面は7。過去年の値に一律適用しない',
  `start_type` CHAR(1) NULL COMMENT 'OMのスロー/ダッシュ表示 S・D',
  PRIMARY KEY (race_id, entry_number, fetch_id),
  FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='各場公式の展示表（大村 OM・浜名湖・蒲郡・常滑・津・尼崎・下関・若松・芦屋・三国・唐津・桐生・戸田・江戸川・鳴門・宮島・徳山・福岡・児島）｜枠別の独自計測・展示評価';

CREATE TABLE `entry_motor_ratings` (
  `race_id` BIGINT UNSIGNED NOT NULL COMMENT 'ページまたはAPIの開催日・場・R番号で races.id を解決',
  `entry_number` TINYINT UNSIGNED NOT NULL COMMENT 'Open APIの枠キーB、場公式の艇番。進入順に依存しない',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `motor_rating` VARCHAR(32) NULL COMMENT '平和島のおかぺん評価、桐生のモーター素性、唐津の出走表の素性、蒲郡のモーターパワー（前節までの10段階・新）、芦屋のモーター履歴の前節評価、常滑のモーター履歴の評価、浜名湖・尼崎のモーター評価・履歴の評価、直前気配のモーター評価、OMのM評価。画像なら凡例で意味を確認して対応する表示記号を保存',
  `acceleration_rating` VARCHAR(32) NULL COMMENT '徳山・福岡の出走表の出足、鳴門のモーター評価、児島のモーター評価、平和島のおかぺん評価、江戸川・唐津・津の出走表・蒲郡の番記者の機力診断・浜名湖・常滑・下関・若松の選手成績・OMの出足。画像なら凡例で意味を確認して対応する表示記号を保存',
  `straight_rating` VARCHAR(32) NULL COMMENT '徳山の伸足、福岡の伸び足、宮島の伸び、鳴門のモーター評価、児島のモーター評価、平和島のおかぺん評価、江戸川・唐津・津の出走表・蒲郡の番記者の機力診断・浜名湖・常滑・下関・若松の選手成績・OMの伸足。画像なら凡例で意味を確認して対応する表示記号を保存',
  `turn_rating` VARCHAR(32) NULL COMMENT '徳山の回足、福岡のまわり足、蒲郡の番記者の機力診断・浜名湖・常滑・下関・若松の選手成績の回足、浜名湖・尼崎の直前気配の回り足、OMの回足。画像なら凡例で意味を確認して対応する表示記号を保存',
  `acceleration_turn_rating` VARCHAR(32) NULL COMMENT '宮島公式 モーター評価「出足・回足」の単一記号',
  `approach_rating` VARCHAR(32) NULL COMMENT '宮島の行足、浜名湖・尼崎公式 直前予想の直前気配「行き足」の表示記号',
  `pit_exit_rating` VARCHAR(32) NULL COMMENT '浜名湖・尼崎公式 直前予想の直前気配「ピット離れ」の表示記号',
  PRIMARY KEY (race_id, entry_number, fetch_id),
  FOREIGN KEY (race_id, entry_number) REFERENCES race_entries (race_id, entry_number),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='大村OM・浜名湖の選手成績、モーター評価・履歴、直前予想、常滑の選手成績・モーター履歴、尼崎のモーター評価・履歴、直前予想、下関・若松の選手成績、芦屋の前節評価、蒲郡の番記者の機力診断、津の出走表｜枠別評価';

CREATE TABLE `racer_comments` (
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `item_index` SMALLINT UNSIGNED NOT NULL COMMENT '取得本文中の発言順にPythonで採番（0始まり）',
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '取得先設定（浜名湖=6、蒲郡=7、常滑=8、津=9、尼崎=13、下関=19、若松=20、芦屋=21、大村=24）',
  `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT '蒲郡の日別JSの登録番号、大村CMの選手リンク、OM・浜名湖・常滑・津・尼崎・下関・若松・芦屋の出走表で番組と照合した登録番号',
  `race_id` BIGINT UNSIGNED NULL COMMENT '発言の対象レースがページで特定できる場合のraces.id',
  `published_at_utc` DATETIME(6) NULL COMMENT 'CMの掲載日＋表示時刻。日付・時刻を確定できた場合のみUTC化',
  `comment_type` VARCHAR(16) NOT NULL COMMENT '発言に付く前検・直前・レース後などのラベルを正規化。判別不能はunknown',
  `body` TEXT NOT NULL COMMENT '宮島・徳山・福岡の選手コメント、住之江の新聞5社特設サイトのprogram[0][].comment、鳴門の選手コメント、児島の選手コメント、蒲郡の前日記事・本日記事、大村CM・OM、浜名湖の選手成績「前日」、三国の選手成績、唐津の選手コメント（前日/直前）、常滑・津・尼崎・下関・若松・芦屋の選手コメント欄の本文',
  `meeting_id` BIGINT UNSIGNED NULL COMMENT '大村・浜名湖・蒲郡・常滑・津・尼崎・下関・若松・芦屋の開催節を公式日程と照合した meetings.id',
  `page_date` DATE NULL COMMENT '浜名湖・常滑・津・尼崎・下関・若松の選択日data-day、蒲郡の日別JSのURL、芦屋の選択タブのリンクdayまたは大村CMのリンクdayで照合した対象開催日（JST）。発言日時とは別。旧行はNULL',
  PRIMARY KEY (fetch_id, item_index),
  INDEX (racer_number, fetch_id),
  INDEX ix_comments_day (stadium_number, page_date, racer_number),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (race_id) REFERENCES races (id),
  FOREIGN KEY (meeting_id) REFERENCES meetings (id),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='宮島・徳山・福岡の選手コメント、住之江の新聞5社特設サイトのprogram[0][].comment、鳴門の選手コメント、児島の選手コメント、蒲郡の前日記事・本日記事、大村CM・OM、浜名湖の選手成績、三国の選手成績、唐津の選手コメント（前日/直前）、常滑・津・尼崎・下関・若松・芦屋の選手コメント｜取得ページ内の1発言';

CREATE TABLE `pre_inspections` (
  `meeting_id` BIGINT UNSIGNED NOT NULL COMMENT '公式日程の場・節初日で meetings.id を解決',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT 'この観測の取得時に発行した source_fetches.id',
  `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT 'INSの登録番号',
  `motor_number` SMALLINT UNSIGNED NULL COMMENT 'INSのモーター番号',
  `boat_number` SMALLINT UNSIGNED NULL COMMENT 'INSのボート番号',
  `time_sec` DECIMAL(6,3) NULL COMMENT 'INSの前検タイム。順位列はソート基準で変わるのでタイム順位には流用しない',
  PRIMARY KEY (meeting_id, racer_number, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (meeting_id) REFERENCES meetings (id),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式 rankingmotor｜開催節・選手別の前検記録';

CREATE TABLE `tide_observations` (
  `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '公式場コードまたはAPIのS。stadiums.stadium_number を参照',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `station_code` VARCHAR(24) NOT NULL COMMENT '気象庁の地点記号。場と地点の対応は管理者が水域を確認して登録',
  `tide_kind` VARCHAR(16) NOT NULL COMMENT 'ファイル種別から predicted（天文潮位）または observed（実測）',
  `target_at_utc` DATETIME(6) NOT NULL COMMENT '資料の対象年月日・時刻をUTC化。時刻系は資料の凡例を参照',
  `height_cm` DECIMAL(8,2) NULL COMMENT '毎時潮位のcm値。欠測記号はNULL',
  `datum` VARCHAR(100) NULL COMMENT '資料の基準面名または零点の記載。基準面が違う数値は直接比較しない',
  PRIMARY KEY (stadium_number, station_code, tide_kind, target_at_utc, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (stadium_number) REFERENCES stadiums (stadium_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='気象庁の潮位表・潮位観測資料｜場に割り当てた地点・対象時刻・資料版';

CREATE TABLE `meeting_standings` (
  `meeting_id` BIGINT UNSIGNED NOT NULL COMMENT '公式日程の場・節初日で meetings.id を解決',
  `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT '公式表の登録番号を racers.racer_number と照合',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `ranking` SMALLINT UNSIGNED NULL COMMENT '得点率一覧の順位。数値以外はNULL',
  `score_rate` DECIMAL(7,3) NULL COMMENT '節間成績の得点率',
  `points` SMALLINT NULL COMMENT '同表の得点。表示値を整数化',
  `penalty_points` SMALLINT NULL COMMENT '同表の減点。原表の符号を保持',
  `remarks` TEXT NULL COMMENT '同表の備考欄。順位除外等の文字を保持',
  `stage_index` SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT 'pointrankの表順（1始まり）。旧行は区分不明の0',
  `stage_label` VARCHAR(255) NULL COMMENT 'pointrankの表見出し。トライアル等の区分',
  PRIMARY KEY (meeting_id, racer_number, fetch_id, stage_index),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (meeting_id) REFERENCES meetings (id),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式 pointrank｜開催節・選手ごとの得点率の各版';

CREATE TABLE `racer_period_stats` (
  `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT '公式表の登録番号を racers.racer_number と照合',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '原資料を取得した source_fetches.id',
  `period_year` SMALLINT UNSIGNED NOT NULL COMMENT '公式ダウンロードリンクの適用年（西暦）',
  `period_half` TINYINT UNSIGNED NOT NULL COMMENT 'ダウンロードリンクの前期=1、後期=2',
  `start_date` DATE NULL COMMENT '算出期間（自）8桁を日付変換',
  `end_date` DATE NULL COMMENT '算出期間（至）8桁を日付変換',
  `class_label` VARCHAR(8) NULL COMMENT '固定長レコードの級をトリム',
  `win_rate` DECIMAL(5,2) NULL COMMENT '勝率4桁を100で割る。0756は7.56',
  `top2_percent` DECIMAL(5,2) NULL COMMENT '複勝率4桁を10で割る。0459は45.9%',
  `starts` SMALLINT UNSIGNED NULL COMMENT '出走回数3桁',
  `average_st` DECIMAL(5,3) NULL COMMENT '平均スタートタイミング3桁を100で割る。016は0.16秒',
  PRIMARY KEY (racer_number, period_year, period_half, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (racer_number) REFERENCES racers (racer_number)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='全国公式のレーサー期別成績ファイル｜選手・適用期・取得版';

CREATE TABLE `racer_comment_analyses` (
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '入力元 racer_comments.fetch_id',
  `item_index` SMALLINT UNSIGNED NOT NULL COMMENT '入力元 racer_comments.item_index。fetch_idと合わせ発言を特定',
  `model_version` VARCHAR(128) NOT NULL COMMENT '推論処理が記録するモデル名と固定バージョン',
  `prompt_hash` BINARY(32) NOT NULL COMMENT 'Pythonで指示テンプレートと出力仕様のSHA-256を計算',
  `acceleration_score` TINYINT NULL COMMENT 'racer_comments.body に対するLLMの出足評価。−2〜2、言及なしはNULL',
  `straight_score` TINYINT NULL COMMENT 'racer_comments.body に対するLLMの伸び評価。−2〜2、言及なしはNULL',
  `turn_score` TINYINT NULL COMMENT 'racer_comments.body に対するLLMの回り足評価。−2〜2、言及なしはNULL',
  `adjustment_planned` BOOLEAN NULL COMMENT 'LLMが整備予定の明示を抽出。判断不能はNULL',
  `analyzed_at_utc` DATETIME(6) NOT NULL COMMENT '推論結果が利用可能になったUTC時刻をPythonが記録',
  PRIMARY KEY (fetch_id, item_index, model_version, prompt_hash),
  FOREIGN KEY (fetch_id, item_index) REFERENCES racer_comments (fetch_id, item_index)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='自前のLLM推論｜発言・モデル版・指示版ごとの解析結果';

CREATE TABLE `collection_attempts` (
  `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT 'MySQL AUTO_INCREMENT',
  `source_kind` VARCHAR(32) NOT NULL COMMENT 'ジョブの取得元識別子',
  `target` VARCHAR(128) NOT NULL COMMENT '処理対象またはZIP内の日別メンバー名',
  `status` VARCHAR(24) NOT NULL COMMENT '実行状態 pending / success / no_event / failed / skipped',
  `target_date` DATE NULL COMMENT '対象開催日または集計基準日（JST）',
  `stadium_number` TINYINT UNSIGNED NULL COMMENT '対象場番号。全国はNULL',
  `race_number` TINYINT UNSIGNED NULL COMMENT '対象レース番号',
  `racer_number` SMALLINT UNSIGNED NULL COMMENT '対象選手の登録番号',
  `fetch_id` BIGINT UNSIGNED NULL COMMENT '保存した原文の source_fetches.id',
  `source_url` TEXT NULL COMMENT '試行した取得URL',
  `started_at_utc` DATETIME(6) NOT NULL COMMENT '試行開始のUTC時計',
  `finished_at_utc` DATETIME(6) NULL COMMENT '試行終了のUTC時計',
  `http_status` SMALLINT UNSIGNED NULL COMMENT 'HTTP応答コード',
  `response_size_bytes` BIGINT UNSIGNED NULL COMMENT 'gzip保存前の本文バイト数',
  `error_message` TEXT NULL COMMENT '処理段階と秘密情報を含まない失敗理由',
  PRIMARY KEY (id),
  INDEX ix_attempt_target (source_kind, target_date, status),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='クローラーの取得・解析・公開｜処理の1試行';

CREATE TABLE `meeting_versions` (
  `meeting_id` BIGINT UNSIGNED NOT NULL COMMENT '公式日程・racelist 開催節履歴｜場・初日で照合したmeetings.id',
  `fetch_id` BIGINT UNSIGNED NOT NULL COMMENT '公式日程・racelist 開催節履歴｜取得元 source_fetches.id',
  `end_date` DATE NULL COMMENT '公式日程・racelist 開催節履歴｜最終日 JST',
  `title` VARCHAR(255) NULL COMMENT '公式日程・racelist 開催節履歴｜開催名称',
  `grade_number` TINYINT UNSIGNED NULL COMMENT '公式日程・racelist 開催節履歴｜照合済みのグレードコード',
  `meeting_type` VARCHAR(40) NULL COMMENT '公式日程・racelist 開催節履歴｜開催区分',
  `grade_label` VARCHAR(32) NULL COMMENT '公式日程・racelist 開催節履歴｜グレード表示',
  `is_night` BOOLEAN NULL COMMENT '公式日程・racelist 開催節履歴｜節の夜間開催表示',
  `night_basis` VARCHAR(32) NULL COMMENT '公式日程・racelist 開催節履歴｜夜間判定の根拠',
  PRIMARY KEY (meeting_id, fetch_id),
  FOREIGN KEY (fetch_id) REFERENCES source_fetches (id),
  FOREIGN KEY (meeting_id) REFERENCES meetings (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='公式日程・racelist 開催節履歴';

CREATE TABLE `prediction_sets` (
  `prediction_id` VARCHAR(64) COLLATE utf8mb4_bin NOT NULL,
  `race_id` BIGINT UNSIGNED NOT NULL,
  `run_id` VARCHAR(128) COLLATE utf8mb4_bin NOT NULL,
  `mode` VARCHAR(8) COLLATE utf8mb4_bin NOT NULL,
  `prediction_at_utc` DATETIME(6) NOT NULL,
  `closed_at_utc` DATETIME(6) NOT NULL,
  `published_at_utc` DATETIME(6) NULL,
  `input_hash` BINARY(32) NOT NULL,
  `fetch_ids` JSON NOT NULL,
  `missing` JSON NOT NULL,
  `created_at_utc` DATETIME(6) NOT NULL,
  PRIMARY KEY (`prediction_id`),
  UNIQUE (`race_id`, `run_id`, `prediction_at_utc`, `input_hash`, `mode`),
  INDEX (`race_id`, `run_id`, `mode`, `prediction_at_utc` DESC, `published_at_utc` DESC, `prediction_id` DESC),
  INDEX (`mode`, `published_at_utc`, `prediction_id`),
  CHECK (`prediction_id` <> '' AND `prediction_id` = TRIM(`prediction_id`)),
  CHECK (`run_id` <> '' AND `run_id` = TRIM(`run_id`)),
  CHECK (`mode` <> '' AND `mode` = TRIM(`mode`)),
  CHECK (`prediction_at_utc` < `closed_at_utc`),
  CHECK (
    (`mode` = 'live' AND `published_at_utc` IS NOT NULL
     AND `prediction_at_utc` <= `published_at_utc` AND `published_at_utc` < `closed_at_utc`)
    OR (`mode` = 'replay' AND `published_at_utc` IS NULL)
  ),
  CHECK (JSON_TYPE(`fetch_ids`) = 'ARRAY' AND JSON_LENGTH(`fetch_ids`) > 0),
  CHECK (JSON_TYPE(`missing`) = 'ARRAY'),
  FOREIGN KEY (`race_id`) REFERENCES `races` (`id`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `trifecta_predictions` (
  `prediction_id` VARCHAR(64) COLLATE utf8mb4_bin NOT NULL,
  `first_entry` TINYINT UNSIGNED NOT NULL,
  `second_entry` TINYINT UNSIGNED NOT NULL,
  `third_entry` TINYINT UNSIGNED NOT NULL,
  `probability` DOUBLE NOT NULL,
  PRIMARY KEY (`prediction_id`, `first_entry`, `second_entry`, `third_entry`),
  CHECK (`prediction_id` <> '' AND `prediction_id` = TRIM(`prediction_id`)),
  CHECK (`first_entry` BETWEEN 1 AND 6),
  CHECK (`second_entry` BETWEEN 1 AND 6),
  CHECK (`third_entry` BETWEEN 1 AND 6),
  CHECK (`first_entry` <> `second_entry`),
  CHECK (`first_entry` <> `third_entry`),
  CHECK (`second_entry` <> `third_entry`),
  CHECK (`probability` BETWEEN 0 AND 1),
  FOREIGN KEY (`prediction_id`) REFERENCES `prediction_sets` (`prediction_id`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE `prediction_evidence` (
  `prediction_id` VARCHAR(64) COLLATE utf8mb4_bin NOT NULL,
  `evidence_id` VARCHAR(64) COLLATE utf8mb4_bin NOT NULL,
  `metric` VARCHAR(128) NOT NULL,
  `entry_number` TINYINT UNSIGNED NOT NULL,
  `value` JSON NOT NULL,
  `unit` VARCHAR(32) NULL,
  `source_table` VARCHAR(64) NOT NULL,
  `fetch_id` BIGINT UNSIGNED NOT NULL,
  `available_at_utc` DATETIME(6) NOT NULL,
  PRIMARY KEY (`prediction_id`, `evidence_id`),
  INDEX (`fetch_id`),
  CHECK (`prediction_id` <> '' AND `prediction_id` = TRIM(`prediction_id`)),
  CHECK (`evidence_id` <> '' AND `evidence_id` = TRIM(`evidence_id`)),
  CHECK (`entry_number` BETWEEN 1 AND 6),
  CHECK (JSON_TYPE(`value`) IN ('INTEGER', 'DOUBLE', 'STRING')),
  FOREIGN KEY (`prediction_id`) REFERENCES `prediction_sets` (`prediction_id`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (`fetch_id`) REFERENCES `source_fetches` (`id`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
