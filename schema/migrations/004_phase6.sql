SET NAMES utf8mb4;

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

ALTER TABLE meeting_standings
  ADD COLUMN `stage_index` SMALLINT UNSIGNED NOT NULL DEFAULT 0 COMMENT 'pointrankの表順（1始まり）。旧行は区分不明の0',
  ADD COLUMN `stage_label` VARCHAR(255) NULL COMMENT 'pointrankの表見出し。トライアル等の区分',
  DROP PRIMARY KEY, ADD PRIMARY KEY (meeting_id, racer_number, fetch_id, stage_index);
