ALTER TABLE motors
  ADD COLUMN `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村公式の展望で一斉交換を確認した source_fetches.id。旧行はNULL',
  ADD CONSTRAINT fk_motors_notice FOREIGN KEY (notice_fetch_id) REFERENCES source_fetches (id);

ALTER TABLE boats
  ADD COLUMN `notice_fetch_id` BIGINT UNSIGNED NULL COMMENT '大村公式の展望で一斉交換を確認した source_fetches.id。旧行はNULL',
  ADD CONSTRAINT fk_boats_notice FOREIGN KEY (notice_fetch_id) REFERENCES source_fetches (id);
