-- Update the generated train/validation/test split for existing databases.
BEGIN;

ALTER TABLE "game_tracker"."games"
    DROP COLUMN IF EXISTS "split_category";

ALTER TABLE "game_tracker"."games"
    ADD COLUMN "split_category" VARCHAR(15) GENERATED ALWAYS AS (
        CASE
            WHEN "commence_time" >= TIMESTAMPTZ '2020-06-06 00:00:00+00'
                AND EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) BETWEEN 2020 AND 2023 THEN 'TRAIN'
            WHEN EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) BETWEEN 2024 AND 2025 THEN 'VALIDATION'
            WHEN EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) = 2026 THEN 'TEST'
            ELSE 'OTHER'
        END
    ) STORED;

COMMIT;
