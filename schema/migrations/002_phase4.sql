-- Phase 4。既存26表に一度だけ適用。既存の観測行は変更しない。
SET NAMES utf8mb4;

ALTER TABLE `stadiums`
  ADD COLUMN `official_name` VARCHAR(64) NULL COMMENT '公式場一覧の正式名称',
  ADD COLUMN `prefecture` VARCHAR(16) NULL COMMENT '公式場一覧の所在地の都道府県';

ALTER TABLE `race_programs`
  ADD COLUMN `grade_label` VARCHAR(32) NULL COMMENT 'Open API R.grade_number_source または programs_v3 grade_label',
  ADD COLUMN `is_night` BOOLEAN NULL COMMENT '出走表の夜間開催表示または名称・18時以降のJST締切から推定',
  ADD COLUMN `night_basis` VARCHAR(32) NULL COMMENT '夜間判定の根拠 official / inferred';

ALTER TABLE `entry_programs`
  ADD COLUMN `rank_label` VARCHAR(32) NULL COMMENT 'Open API E.rank_number_source',
  ADD COLUMN `branch_label` VARCHAR(32) NULL COMMENT 'Open API E.branch_number_source',
  ADD COLUMN `birthplace_label` VARCHAR(32) NULL COMMENT 'Open API E.birthplace_number_source',
  ADD COLUMN `national_first_percent` DECIMAL(6,3) NULL COMMENT '番組の全国1着率（%）。勝率は対象外',
  ADD COLUMN `local_first_percent` DECIMAL(6,3) NULL COMMENT '番組の当地1着率（%）。勝率は対象外';

ALTER TABLE `entry_previews`
  ADD COLUMN `propeller_changed` BOOLEAN NULL COMMENT '直前情報のプロペラ交換表示',
  ADD COLUMN `parts_changed_count` SMALLINT UNSIGNED NULL COMMENT 'Open API P.parts の quantity 合計（個）';

ALTER TABLE `race_weather`
  ADD COLUMN `weather_label` VARCHAR(32) NULL COMMENT 'Open API preview/result.weather_number_source',
  ADD COLUMN `wind_direction_label` VARCHAR(64) NULL COMMENT 'Open API preview/result.wind_direction_number_source または公式風向画像',
  ADD COLUMN `relative_wind_direction` VARCHAR(32) NULL COMMENT '風向と場別水面方位から相対風向へ変換',
  ADD COLUMN `wind_mapping_version` VARCHAR(32) NULL COMMENT '相対風向の変換表の版';

ALTER TABLE `race_conditions`
  ADD COLUMN `race_status` VARCHAR(24) NULL COMMENT '公式告知に基づく開催状態',
  ADD COLUMN `status_label` VARCHAR(64) NULL COMMENT '公式告知の原表記';

ALTER TABLE `race_results`
  ADD COLUMN `result_status` VARCHAR(24) NULL COMMENT '結果欄の確定・中止・不成立区分',
  ADD COLUMN `technique_label` VARCHAR(32) NULL COMMENT 'Open API R.result.technique_number_source';

ALTER TABLE `entry_results`
  ADD COLUMN `racer_name` VARCHAR(80) NULL COMMENT 'Open API T.name または結果欄の氏名',
  ADD COLUMN `accident_info` VARCHAR(64) NULL COMMENT '結果欄の事故区分',
  ADD COLUMN `race_time_label` VARCHAR(32) NULL COMMENT 'raceresult 走破タイム欄の原文',
  ADD COLUMN `race_time_sec` DECIMAL(8,3) NULL COMMENT 'raceresult 走破タイムの分を60倍し秒に加算（秒）';

ALTER TABLE `payouts`
  ADD COLUMN `popularity` SMALLINT UNSIGNED NULL COMMENT 'raceresult 払戻表の人気順位（位）';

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
