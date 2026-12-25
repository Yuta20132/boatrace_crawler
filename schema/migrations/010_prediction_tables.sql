-- Prediction tables for existing schemas. Parent tables races and source_fetches must already exist.
-- Apply once to the live schema. Do not run against a schema that already has these tables.

SET NAMES utf8mb4;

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
