/* ============================================================
   queries.sql
   Full set of analytical queries for the Pokemon Competitive Meta
   Analysis project. Run against the PokemonMeta database (after
   schema.sql + load_to_sql.py have created and populated the tables).

   Section A (1-8):  Core analysis - usage, correlation, typing,
                      generation comparison, volatility
   Section B (9-14): Deeper dives - stat buckets, mono/dual typing,
                      consistency, legacy tracking, outliers
   ============================================================ */

USE PokemonMeta;
GO


/* ------------------------------------------------------------
   1. TOP 20 MOST-USED POKEMON (gen9ou, averaged across 12 months)
   Basic leaderboard - the obvious "what's good right now" answer.
   ------------------------------------------------------------ */
SELECT TOP 20
    t.pokemon_name,
    ROUND(AVG(t.usage_pct), 2) AS avg_usage_pct,
    d.type1,
    d.type2,
    d.base_stat_total
FROM fact_gen9ou_trend t
JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
GROUP BY t.pokemon_name, d.type1, d.type2, d.base_stat_total
ORDER BY avg_usage_pct DESC;
GO


/* ------------------------------------------------------------
   2. MONTH-OVER-MONTH USAGE CHANGE
   Uses LAG() to compute how much each Pokemon's usage moved from the
   previous month - good for spotting risers/fallers, not just a
   static snapshot. Filtered to Pokemon that were top-30 at some point,
   otherwise this is noisy with low-usage Pokemon.
   ------------------------------------------------------------ */
WITH top_pokemon AS (
    SELECT DISTINCT pokemon_name
    FROM fact_gen9ou_trend
    WHERE rank <= 30
),
monthly AS (
    SELECT t.pokemon_name, t.year_month, t.usage_pct,
           LAG(t.usage_pct) OVER (PARTITION BY t.pokemon_name ORDER BY t.year_month) AS prev_month_pct
    FROM fact_gen9ou_trend t
    WHERE t.pokemon_name IN (SELECT pokemon_name FROM top_pokemon)
)
SELECT
    pokemon_name,
    year_month,
    usage_pct,
    prev_month_pct,
    ROUND(usage_pct - prev_month_pct, 2) AS month_over_month_change
FROM monthly
WHERE prev_month_pct IS NOT NULL
ORDER BY ABS(usage_pct - prev_month_pct) DESC;
GO


/* ------------------------------------------------------------
   3. STAT TOTAL vs USAGE CORRELATION (Pearson's r)
   SQL Server has no built-in CORR() function, so this computes it
   from the raw formula:

     r = (n*Σxy - Σx*Σy) / sqrt((n*Σx² - (Σx)²) * (n*Σy² - (Σy)²))

   x = base_stat_total, y = avg usage_pct (one row per Pokemon).
   Answers the core project question: does a higher stat total
   actually predict higher usage, or is popularity driven by other
   factors (movepool, typing, "is it fun to play")?
   ------------------------------------------------------------ */
WITH pokemon_avg_usage AS (
    SELECT
        t.pokemon_name,
        AVG(t.usage_pct) AS avg_usage_pct,
        d.base_stat_total
    FROM fact_gen9ou_trend t
    JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
    WHERE d.base_stat_total IS NOT NULL
    GROUP BY t.pokemon_name, d.base_stat_total
),
stats AS (
    SELECT
        COUNT(*) AS n,
        SUM(CAST(base_stat_total AS FLOAT)) AS sum_x,
        SUM(avg_usage_pct) AS sum_y,
        SUM(CAST(base_stat_total AS FLOAT) * avg_usage_pct) AS sum_xy,
        SUM(CAST(base_stat_total AS FLOAT) * base_stat_total) AS sum_x2,
        SUM(avg_usage_pct * avg_usage_pct) AS sum_y2
    FROM pokemon_avg_usage
)
SELECT
    n AS pokemon_count,
    ROUND(
        (n * sum_xy - sum_x * sum_y)
        / NULLIF(SQRT((n * sum_x2 - POWER(sum_x, 2)) * (n * sum_y2 - POWER(sum_y, 2))), 0)
    , 4) AS pearson_correlation_stat_total_vs_usage
FROM stats;
GO


/* ------------------------------------------------------------
   4. SPEED-ONLY vs USAGE CORRELATION
   Same formula, isolated to just the Speed stat - tests whether
   Speed alone predicts usage rank better than overall stat total
   (a common competitive-Pokemon belief worth actually verifying).
   ------------------------------------------------------------ */
WITH pokemon_avg_usage AS (
    SELECT
        t.pokemon_name,
        AVG(t.usage_pct) AS avg_usage_pct,
        d.speed
    FROM fact_gen9ou_trend t
    JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
    WHERE d.speed IS NOT NULL
    GROUP BY t.pokemon_name, d.speed
),
stats AS (
    SELECT
        COUNT(*) AS n,
        SUM(CAST(speed AS FLOAT)) AS sum_x,
        SUM(avg_usage_pct) AS sum_y,
        SUM(CAST(speed AS FLOAT) * avg_usage_pct) AS sum_xy,
        SUM(CAST(speed AS FLOAT) * speed) AS sum_x2,
        SUM(avg_usage_pct * avg_usage_pct) AS sum_y2
    FROM pokemon_avg_usage
)
SELECT
    n AS pokemon_count,
    ROUND(
        (n * sum_xy - sum_x * sum_y)
        / NULLIF(SQRT((n * sum_x2 - POWER(sum_x, 2)) * (n * sum_y2 - POWER(sum_y, 2))), 0)
    , 4) AS pearson_correlation_speed_vs_usage
FROM stats;
GO


/* ------------------------------------------------------------
   5. TYPE DISTRIBUTION IN OU
   Which types are over/underrepresented in the competitive metagame,
   and does a type's popularity correlate with average usage.
   Counts each Pokemon once per type slot (type1 and type2 both count).
   ------------------------------------------------------------ */
WITH pokemon_types AS (
    SELECT pokemon_name, type1 AS ptype FROM dim_pokemon WHERE type1 IS NOT NULL
    UNION ALL
    SELECT pokemon_name, type2 AS ptype FROM dim_pokemon WHERE type2 IS NOT NULL
),
pokemon_avg_usage AS (
    SELECT pokemon_name, AVG(usage_pct) AS avg_usage_pct
    FROM fact_gen9ou_trend
    GROUP BY pokemon_name
)
SELECT
    pt.ptype AS pokemon_type,
    COUNT(DISTINCT pt.pokemon_name) AS pokemon_count,
    ROUND(AVG(u.avg_usage_pct), 2) AS avg_usage_pct_for_type
FROM pokemon_types pt
JOIN pokemon_avg_usage u ON u.pokemon_name = pt.pokemon_name
GROUP BY pt.ptype
ORDER BY avg_usage_pct_for_type DESC;
GO


/* ------------------------------------------------------------
   6. GENERATION POWER CREEP COMPARISON
   Compares average base stat total and average usage concentration
   (how "top-heavy" the meta is) across each generation's peak month.
   A rising avg_base_stat_total across generations = power creep.
   A rising top10_usage_share = a more centralized/less diverse meta.
   ------------------------------------------------------------ */
WITH gen_stats AS (
    SELECT
        c.generation,
        c.pokemon_name,
        c.usage_pct,
        c.rank,
        d.base_stat_total
    FROM fact_gen_comparison c
    JOIN dim_pokemon d ON d.pokemon_name = c.pokemon_name
),
top10_share AS (
    SELECT generation, SUM(usage_pct) AS top10_usage_sum
    FROM gen_stats
    WHERE rank <= 10
    GROUP BY generation
)
SELECT
    g.generation,
    COUNT(*) AS pokemon_tracked,
    ROUND(AVG(g.base_stat_total), 1) AS avg_base_stat_total,
    ROUND(MAX(g.base_stat_total * 1.0), 0) AS highest_stat_total,
    ROUND(t.top10_usage_sum, 2) AS top10_combined_usage_pct
FROM gen_stats g
JOIN top10_share t ON t.generation = g.generation
GROUP BY g.generation, t.top10_usage_sum
ORDER BY
    CASE g.generation
        WHEN 'gen6' THEN 6 WHEN 'gen7' THEN 7
        WHEN 'gen8' THEN 8 WHEN 'gen9' THEN 9
    END;
GO


/* ------------------------------------------------------------
   7. TYPE POPULARITY SHIFT ACROSS GENERATIONS
   For each generation's peak month, which types made up the largest
   share of usage - shows whether certain types have fallen in/out
   of favor as the game (and its mechanics, like Terastallization
   in gen9) has evolved.
   ------------------------------------------------------------ */
WITH gen_types AS (
    SELECT c.generation, c.usage_pct, d.type1 AS ptype
    FROM fact_gen_comparison c
    JOIN dim_pokemon d ON d.pokemon_name = c.pokemon_name
    WHERE d.type1 IS NOT NULL

    UNION ALL

    SELECT c.generation, c.usage_pct, d.type2 AS ptype
    FROM fact_gen_comparison c
    JOIN dim_pokemon d ON d.pokemon_name = c.pokemon_name
    WHERE d.type2 IS NOT NULL
)
SELECT
    generation,
    ptype AS pokemon_type,
    ROUND(SUM(usage_pct), 2) AS total_usage_pct,
    COUNT(*) AS pokemon_count
FROM gen_types
GROUP BY generation, ptype
ORDER BY
    CASE generation
        WHEN 'gen6' THEN 6 WHEN 'gen7' THEN 7
        WHEN 'gen8' THEN 8 WHEN 'gen9' THEN 9
    END,
    total_usage_pct DESC;
GO


/* ------------------------------------------------------------
   8. MOST VOLATILE POKEMON (gen9ou trend)
   Standard deviation of usage_pct across the 12 tracked months -
   identifies Pokemon whose popularity swung the most (balance patch
   reactions, tournament results influencing the ladder, etc.)
   vs. Pokemon that stayed consistently used or unused.
   ------------------------------------------------------------ */
SELECT TOP 15
    pokemon_name,
    ROUND(AVG(usage_pct), 2) AS avg_usage_pct,
    ROUND(STDEV(usage_pct), 2) AS usage_stddev,
    ROUND(MAX(usage_pct) - MIN(usage_pct), 2) AS usage_range
FROM fact_gen9ou_trend
GROUP BY pokemon_name
HAVING AVG(usage_pct) > 1.0   -- ignore noise from barely-used Pokemon
ORDER BY usage_stddev DESC;
GO


/* ============================================================
   SECTION B: DEEPER DIVES (queries 9-14)
   Built on patterns found in Section A - centralization, the
   weak stat/usage correlation, and type imbalance.
   ============================================================ */

/* ------------------------------------------------------------
   9. STAT TOTAL BUCKETS vs AVG USAGE
   The correlation in query 3 (r=0.31) is honest but hard to picture.
   This buckets Pokemon into stat-total ranges and shows avg usage per
   bucket - a much more readable/chartable version of the same finding.
   Good for a Power BI bar chart: does usage climb steadily by bucket,
   or is there a threshold effect?
   ------------------------------------------------------------ */
WITH pokemon_avg_usage AS (
    SELECT
        t.pokemon_name,
        AVG(t.usage_pct) AS avg_usage_pct,
        d.base_stat_total
    FROM fact_gen9ou_trend t
    JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
    WHERE d.base_stat_total IS NOT NULL
    GROUP BY t.pokemon_name, d.base_stat_total
)
SELECT
    CASE
        WHEN base_stat_total < 450 THEN '1: Under 450'
        WHEN base_stat_total < 500 THEN '2: 450-499'
        WHEN base_stat_total < 550 THEN '3: 500-549'
        WHEN base_stat_total < 600 THEN '4: 550-599'
        WHEN base_stat_total < 650 THEN '5: 600-649'
        ELSE '6: 650+'
    END AS stat_total_bucket,
    COUNT(*) AS pokemon_count,
    ROUND(AVG(avg_usage_pct), 3) AS avg_usage_pct
FROM pokemon_avg_usage
GROUP BY
    CASE
        WHEN base_stat_total < 450 THEN '1: Under 450'
        WHEN base_stat_total < 500 THEN '2: 450-499'
        WHEN base_stat_total < 550 THEN '3: 500-549'
        WHEN base_stat_total < 600 THEN '4: 550-599'
        WHEN base_stat_total < 650 THEN '5: 600-649'
        ELSE '6: 650+'
    END
ORDER BY stat_total_bucket;
GO


/* ------------------------------------------------------------
   10. MONO-TYPE vs DUAL-TYPE USAGE
   Does having a second type (more resistances/weaknesses to juggle,
   but more offensive/defensive utility) correlate with higher usage?
   ------------------------------------------------------------ */
WITH pokemon_avg_usage AS (
    SELECT
        t.pokemon_name,
        AVG(t.usage_pct) AS avg_usage_pct,
        d.type2
    FROM fact_gen9ou_trend t
    JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
    GROUP BY t.pokemon_name, d.type2
)
SELECT
    CASE WHEN type2 IS NULL THEN 'Mono-type' ELSE 'Dual-type' END AS typing,
    COUNT(*) AS pokemon_count,
    ROUND(AVG(avg_usage_pct), 3) AS avg_usage_pct,
    ROUND(MAX(avg_usage_pct), 2) AS max_usage_pct
FROM pokemon_avg_usage
GROUP BY CASE WHEN type2 IS NULL THEN 'Mono-type' ELSE 'Dual-type' END;
GO


/* ------------------------------------------------------------
   11. MOST CONSISTENT "STAPLE" POKEMON
   Inverse of query 8 (volatility) - lowest usage_stddev among
   Pokemon with meaningfully high average usage. These are the
   metagame's dependable staples vs. the volatile trend-chasers.
   ------------------------------------------------------------ */
SELECT TOP 15
    pokemon_name,
    ROUND(AVG(usage_pct), 2) AS avg_usage_pct,
    ROUND(STDEV(usage_pct), 2) AS usage_stddev
FROM fact_gen9ou_trend
GROUP BY pokemon_name
HAVING AVG(usage_pct) > 5.0   -- only look at genuinely relevant Pokemon
ORDER BY usage_stddev ASC;
GO


/* ------------------------------------------------------------
   12. LEGACY POKEMON ACROSS GENERATIONS
   Some Pokemon appear in multiple generations' peak-month snapshots
   (e.g. Tyranitar, Landorus-Therian). This tracks how the SAME
   Pokemon's usage rank changed as the game evolved around it -
   a more personal "career arc" view than the aggregate gen comparison.
   ------------------------------------------------------------ */
SELECT
    pokemon_name,
    generation,
    rank,
    usage_pct
FROM fact_gen_comparison
WHERE pokemon_name IN (
    SELECT pokemon_name
    FROM fact_gen_comparison
    GROUP BY pokemon_name
    HAVING COUNT(DISTINCT generation) >= 3   -- appeared in 3+ generations
)
ORDER BY pokemon_name,
    CASE generation
        WHEN 'gen6' THEN 6 WHEN 'gen7' THEN 7
        WHEN 'gen8' THEN 8 WHEN 'gen9' THEN 9
    END;
GO


/* ------------------------------------------------------------
   13. META DIVERSITY OVER TIME (gen9ou trend)
   Query 6 found the meta has gotten more "top-heavy" across
   generations. This checks whether that centralization is also
   visible WITHIN gen9's own 12-month window - is the top-10 combined
   usage share creeping up month by month, or holding steady?
   ------------------------------------------------------------ */
SELECT
    year_month,
    COUNT(DISTINCT pokemon_name) AS distinct_pokemon_used,
    ROUND(SUM(CASE WHEN rank <= 10 THEN usage_pct ELSE 0 END), 2) AS top10_usage_share,
    ROUND(SUM(CASE WHEN rank <= 30 THEN usage_pct ELSE 0 END), 2) AS top30_usage_share
FROM fact_gen9ou_trend
GROUP BY year_month
ORDER BY year_month;
GO


/* ------------------------------------------------------------
   14. BIGGEST OUTLIERS: OVER- and UNDER-PERFORMERS
   Given the weak stat/usage correlation (r=0.31), which specific
   Pokemon most defy it? "Overperformers" = low stat total, high
   usage (good movepool/ability carrying them). "Underperformers" =
   high stat total, low usage (stats alone aren't enough).
   Uses a simple z-score-style rank gap between stat rank and usage rank.
   ------------------------------------------------------------ */
WITH pokemon_avg_usage AS (
    SELECT
        t.pokemon_name,
        AVG(t.usage_pct) AS avg_usage_pct,
        d.base_stat_total
    FROM fact_gen9ou_trend t
    JOIN dim_pokemon d ON d.pokemon_name = t.pokemon_name
    WHERE d.base_stat_total IS NOT NULL
    GROUP BY t.pokemon_name, d.base_stat_total
),
ranked AS (
    SELECT
        pokemon_name,
        avg_usage_pct,
        base_stat_total,
        RANK() OVER (ORDER BY avg_usage_pct DESC) AS usage_rank,
        RANK() OVER (ORDER BY base_stat_total DESC) AS stat_rank
    FROM pokemon_avg_usage
)
SELECT TOP 15
    pokemon_name,
    base_stat_total,
    ROUND(avg_usage_pct, 2) AS avg_usage_pct,
    stat_rank,
    usage_rank,
    (stat_rank - usage_rank) AS rank_gap   -- positive = overperformer, negative = underperformer
FROM ranked
ORDER BY rank_gap DESC;   -- flip to ASC to see the biggest underperformers instead
GO