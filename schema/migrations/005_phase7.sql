ALTER TABLE racer_comments
  ADD COLUMN page_date DATE NULL COMMENT '大村CMの過去コメントリンクdayで照合した対象開催日（JST）。発言日時とは別。旧行はNULL',
  ADD INDEX ix_comments_day (stadium_number, page_date, racer_number);
