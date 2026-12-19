ALTER TABLE motors
  MODIFY COLUMN `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村の展望または浜名湖の機材一覧で使用開始を確認した source_fetches.id。旧行はNULL';

ALTER TABLE boats
  MODIFY COLUMN `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村の展望または浜名湖の機材一覧で使用開始を確認した source_fetches.id。旧行はNULL';

ALTER TABLE entry_motor_ratings
  MODIFY COLUMN `motor_rating` VARCHAR(32) NULL COMMENT '浜名湖のモーター評価・履歴の評価、直前気配のモーター評価、OMのM評価。画像なら凡例で意味を確認して対応する表示記号を保存',
  MODIFY COLUMN `acceleration_rating` VARCHAR(32) NULL COMMENT '浜名湖の選手成績・OMの出足。画像なら凡例で意味を確認して対応する表示記号を保存',
  MODIFY COLUMN `straight_rating` VARCHAR(32) NULL COMMENT '浜名湖の選手成績・OMの伸足。画像なら凡例で意味を確認して対応する表示記号を保存',
  MODIFY COLUMN `turn_rating` VARCHAR(32) NULL COMMENT '浜名湖の選手成績の回足・直前気配の回り足、OMの回足。画像なら凡例で意味を確認して対応する表示記号を保存',
  ADD COLUMN `approach_rating` VARCHAR(32) NULL COMMENT '浜名湖公式 直前予想の直前気配「行き足」の表示記号',
  ADD COLUMN `pit_exit_rating` VARCHAR(32) NULL COMMENT '浜名湖公式 直前予想の直前気配「ピット離れ」の表示記号',
  COMMENT='大村OM・浜名湖の選手成績、モーター評価・履歴、直前予想｜枠別評価';

ALTER TABLE racer_comments
  MODIFY COLUMN `stadium_number` TINYINT UNSIGNED NOT NULL COMMENT '取得先設定（浜名湖=6、大村=24）',
  MODIFY COLUMN `racer_number` SMALLINT UNSIGNED NOT NULL COMMENT '大村CMの選手リンク、OM・浜名湖の出走表で番組と照合した登録番号',
  MODIFY COLUMN `body` TEXT NOT NULL COMMENT '大村CM・OMまたは浜名湖の選手成績「前日」のコメント本文',
  MODIFY COLUMN `meeting_id` BIGINT UNSIGNED NULL COMMENT '大村・浜名湖の開催節を公式日程と照合した meetings.id',
  MODIFY COLUMN `page_date` DATE NULL COMMENT '浜名湖の選択日data-dayまたは大村CMのリンクdayで照合した対象開催日（JST）。発言日時とは別。旧行はNULL',
  COMMENT='大村CM・OM、浜名湖の選手成績｜取得ページ内の1発言';
