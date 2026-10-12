-- Step 1: Create the new database (Run this while connected to 'postgres')
--CREATE DATABASE bettor_db;

-- Step 2: Connect to 'bettor_db' before executing the statements below.

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Create custom schema for game tracking
CREATE SCHEMA IF NOT EXISTS "game_tracker";

-- Set search path to use game_tracker schema
SET search_path TO "game_tracker", "public";

-- Core Entities
CREATE TABLE "game_tracker"."sports" (
    "sport_key" VARCHAR(50) PRIMARY KEY,
    "group_name" VARCHAR(50),
    "title" VARCHAR(100)
);

CREATE TABLE "game_tracker"."bookmakers" (
    "bookmaker_key" VARCHAR(50) PRIMARY KEY,
    "title" VARCHAR(100)
);

CREATE TABLE "game_tracker"."games" (
    "game_id" VARCHAR(64) PRIMARY KEY, -- Hash from team names + commence_time
    "sport_key" VARCHAR(50) REFERENCES "game_tracker"."sports"("sport_key"),
    "home_team" VARCHAR(100) NOT NULL,
    "away_team" VARCHAR(100) NOT NULL,
    "commence_time" TIMESTAMP WITH TIME ZONE NOT NULL,
    "season_year" INT GENERATED ALWAYS AS (EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC'))) STORED,
    "split_category" VARCHAR(15) GENERATED ALWAYS AS (
        CASE 
            WHEN "commence_time" >= TIMESTAMPTZ '2020-06-06 00:00:00+00'
                AND EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) BETWEEN 2020 AND 2023 THEN 'TRAIN'
            WHEN EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) BETWEEN 2024 AND 2025 THEN 'VALIDATION'
            WHEN EXTRACT(YEAR FROM ("commence_time" AT TIME ZONE 'UTC')) = 2026 THEN 'TEST'
            ELSE 'OTHER'
        END
    ) STORED
);

CREATE TABLE "game_tracker"."scores" (
    "game_id" VARCHAR(64) PRIMARY KEY REFERENCES "game_tracker"."games"("game_id"),
    "home_score" INT,
    "away_score" INT,
    "completed" BOOLEAN DEFAULT FALSE,
    "last_update" TIMESTAMP WITH TIME ZONE
);

-- Point-in-Time Market Snapshots
CREATE TABLE "game_tracker"."market_snapshots" (
    "snapshot_id" BIGSERIAL PRIMARY KEY,
    "game_id" VARCHAR(64) REFERENCES "game_tracker"."games"("game_id"),
    "bookmaker_key" VARCHAR(50) REFERENCES "game_tracker"."bookmakers"("bookmaker_key"),
    "snapshot_timestamp" TIMESTAMP WITH TIME ZONE NOT NULL,
    
    -- Spread Markets
    "home_spread" FLOAT,
    "home_spread_price" INT,
    "away_spread" FLOAT,
    "away_spread_price" INT,
    
    -- H2H / Moneyline Markets
    "home_h2h_price" INT,
    "away_h2h_price" INT,
    
    CONSTRAINT "unq_game_book_time" UNIQUE ("game_id", "bookmaker_key", "snapshot_timestamp")
);