SET NAMES utf8mb4;

ALTER TABLE odds_snapshots
  ADD COLUMN page_kind VARCHAR(16) NOT NULL DEFAULT 'odds3t' COMMENT '全国公式URLの画面名。旧行は3連単',
  ADD COLUMN scheduled_at_utc DATETIME(6) NULL COMMENT '番組の締切から逆算した取得予定UTC。手動はNULL',
  ADD COLUMN deadline_at_utc DATETIME(6) NULL COMMENT '取得時の公開済み番組の締切予定UTC',
  ADD UNIQUE KEY uq_odds_slot (race_id, page_kind, scheduled_at_utc),
  ADD CHECK (page_kind IN ('odds3t','odds3f','odds2tf','oddsk','oddstf')),
  ADD CHECK (scheduled_at_utc IS NULL OR (deadline_at_utc IS NOT NULL AND scheduled_at_utc < deadline_at_utc)),
  COMMENT='全国公式オッズ｜1画面の取得1回';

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
