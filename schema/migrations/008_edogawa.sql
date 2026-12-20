ALTER TABLE original_exhibitions
  ADD COLUMN exhibition_rating_mark VARCHAR(8) NULL COMMENT '江戸川公式 直前情報の展示評価画像の記号（◎○△×）' AFTER exhibition_rating;
