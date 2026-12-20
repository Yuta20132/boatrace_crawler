ALTER TABLE entry_motor_ratings
  ADD COLUMN acceleration_turn_rating VARCHAR(32) NULL COMMENT '宮島公式 モーター評価「出足・回足」の単一記号' AFTER turn_rating;
