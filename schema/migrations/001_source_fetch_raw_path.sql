-- Phase 2 より前に初期化したスキーマに一度だけ適用する。
ALTER TABLE source_fetches
  MODIFY raw_path VARCHAR(512) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin
    NOT NULL COMMENT 'クローラーが生成する圧縮JSON/HTMLの相対パス',
  ADD UNIQUE KEY uq_source_fetches_raw_path (raw_path);
