/* ============================================================
   schema.sql
   Star schema for the Pokemon Competitive Meta Analysis project.

   dim_pokemon          - one row per Pokemon: stats + typing
   fact_gen9ou_trend     - 12-month gen9ou usage trend (2025-07 to 2026-06)
   fact_gen_comparison   - gen6-gen9 OU usage at each generation's real
                           peak-popularity month

   Run this against the PokemonMeta database before loading data.
   Safe to re-run: drops and recreates tables each time.
   ============================================================ */

USE PokemonMeta;
GO

IF OBJECT_ID('dbo.fact_gen9ou_trend', 'U') IS NOT NULL DROP TABLE dbo.fact_gen9ou_trend;
IF OBJECT_ID('dbo.fact_gen_comparison', 'U') IS NOT NULL DROP TABLE dbo.fact_gen_comparison;
IF OBJECT_ID('dbo.dim_pokemon', 'U') IS NOT NULL DROP TABLE dbo.dim_pokemon;
GO

CREATE TABLE dbo.dim_pokemon (
    pokemon_name     NVARCHAR(100) NOT NULL PRIMARY KEY,
    pokeapi_slug     NVARCHAR(100) NULL,
    type1            NVARCHAR(20)  NULL,
    type2            NVARCHAR(20)  NULL,
    hp               SMALLINT      NULL,
    attack           SMALLINT      NULL,
    defense          SMALLINT      NULL,
    special_attack   SMALLINT      NULL,
    special_defense  SMALLINT      NULL,
    speed            SMALLINT      NULL,
    base_stat_total  SMALLINT      NULL,
    height           SMALLINT      NULL,
    weight           SMALLINT      NULL
);
GO

CREATE TABLE dbo.fact_gen9ou_trend (
    trend_id      INT IDENTITY(1,1) PRIMARY KEY,
    pokemon_name  NVARCHAR(100) NOT NULL,
    rank          SMALLINT      NOT NULL,
    usage_pct     DECIMAL(7,4)  NOT NULL,
    year_month    CHAR(7)       NOT NULL,   -- 'YYYY-MM'
    cutoff_used   VARCHAR(10)   NULL,
    CONSTRAINT fk_trend_pokemon FOREIGN KEY (pokemon_name)
        REFERENCES dbo.dim_pokemon(pokemon_name)
);
GO

CREATE TABLE dbo.fact_gen_comparison (
    comparison_id     INT IDENTITY(1,1) PRIMARY KEY,
    pokemon_name       NVARCHAR(100) NOT NULL,
    generation          VARCHAR(10)   NOT NULL,   -- 'gen6', 'gen7', etc.
    rank                SMALLINT      NOT NULL,
    usage_pct           DECIMAL(7,4)  NOT NULL,
    year_month          CHAR(7)       NOT NULL,
    cutoff_used         VARCHAR(10)   NULL,
    format_code_used    VARCHAR(20)   NULL,
    is_peak_month       BIT           NOT NULL DEFAULT 1,
    CONSTRAINT fk_comparison_pokemon FOREIGN KEY (pokemon_name)
        REFERENCES dbo.dim_pokemon(pokemon_name)
);
GO

-- Helpful indexes for the queries/dashboard filters we'll be running
CREATE INDEX idx_trend_month ON dbo.fact_gen9ou_trend(year_month);
CREATE INDEX idx_trend_pokemon ON dbo.fact_gen9ou_trend(pokemon_name);
CREATE INDEX idx_comparison_gen ON dbo.fact_gen_comparison(generation);
CREATE INDEX idx_comparison_pokemon ON dbo.fact_gen_comparison(pokemon_name);
GO