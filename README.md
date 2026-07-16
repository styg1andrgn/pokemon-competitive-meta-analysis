# Pokémon Competitive Meta Analysis

An end-to-end data project analyzing 12 years of Pokémon competitive battling data (Smogon OU tier, Gen 6 → Gen 9), from raw web scraping through SQL analysis to an interactive Power BI dashboard.

**Stack:** Python (scraping + cleaning) · SQL Server (star schema + analytical queries) · Power BI (6-page interactive dashboard)

---

## 📊 The Dashboard

**Usage Leaderboard** — Top 20 Pokémon by average usage, colored by type, with a month slicer
![Usage Leaderboard](screenshots/Screenshot1.png)

**Stats vs Usage** — Visualizing the r = 0.31 correlation between base stats and competitive usage
![Stats vs Usage](screenshots/Screenshot2.png)

**Trend & Volatility** — 12-month usage trends alongside a ranked volatility table
![Trend & Volatility](screenshots/Screenshot3.png)

**Typing Analysis** — Mono vs. dual-type usage, per-type breakdown, and headline KPI cards
![Typing Analysis](screenshots/Screenshot4.png)

The dashboard has 6 pages:
1. **Usage Leaderboard** — Top 20 Pokémon by usage, filterable by month, colored by type
2. **Stats vs Usage** — Does a higher base stat total predict higher usage? (Spoiler: only weakly)
3. **Generation Comparison** — Has the competitive meta gotten more "powerful" over a decade of games?
4. **Trend & Volatility** — 12-month usage trends and which Pokémon are the most/least stable picks
5. **Typing Analysis** — How much does typing (mono vs. dual, and which type) affect usage?
6. **Generational Stories** — Individual Pokémon tracked across four generations, including a clear ban/rise story

---

## 🔍 Key Findings

- **Stat total only weakly predicts usage** (Pearson r = 0.31). Ability, movepool, and role matter more than raw stats — the clearest evidence is **Smeargle** and **Ditto**, two of the worst-statted Pokémon in the game, both overperforming massively due to unique mechanics (Sketch and Imposter).
- **Dual-type Pokémon average ~4x higher usage than mono-type** (1.23% vs. 0.33%).
- **Steel is the most efficient type** — only 46 Pokémon carry that typing, but they average the highest usage of any type (2.11%), while Water (109 Pokémon) and Grass (107 Pokémon) are the most common but among the least-used per Pokémon.
- **No real "power creep" across generations** — average base stat totals have stayed flat (~414–428) from Gen 6 to Gen 9. But the **top-10 Pokémon's combined usage share more than doubled** (137% → 275%), meaning the metagame has become far more centralized around fewer dominant picks, not objectively stronger.
- **Azumarill's usage collapsed from 9.72% (Gen 6) to 1.40% (Gen 7)** — a strong signal of a competitive ban. **Amoonguss shows the opposite arc**, climbing from 0.14% to 10.94% over the same span, a genuine long-term riser.
- Gen 6's actual peak popularity month within Smogon's scrapable archive was **September 2016** — not near its 2013 launch, but right at the tail end of its lifespan, just before Gen 7 took over.

---

## 🏗️ Pipeline

```
Smogon.com (scrape)  →  PokéAPI (enrich)  →  Python (clean)  →  SQL Server (model + analyze)  →  Power BI (visualize)
```

### 1. Scraping (`scrape_smogon.py`)
- Pulls Smogon's monthly OU usage stats — plain-text files, not HTML (`smogon.com/stats/{YYYY-MM}/{format}-{cutoff}.txt`)
- **12 months of Gen 9 OU** (Jul 2025 – Jun 2026) for trend analysis
- **Gen 6–9 OU snapshots at each generation's true peak-popularity month**, found programmatically by checking `Total battles` across multiple candidate months per generation — not guessed from release dates
- Handles a real naming-convention change: pre-Gen 7 files used plain `ou` instead of `gen6ou`, since Smogon didn't need to distinguish generations until multiple were tracked simultaneously

### 2. Enrichment (`fetch_pokeapi.py`)
- Fetches base stats and typing for all 1,157 unique Pokémon names found in the scraped data
- Normalizes Smogon's naming conventions (e.g. `Landorus-Therian`, `Farfetch'd`, `Zygarde-10%`) into PokéAPI-compatible slugs, with a manual override dictionary for edge cases and a fallback strategy for species where PokéAPI has no bare-name variety (e.g. `Wormadam` → `wormadam-plant`)
- Retries with backoff on network failures, checkpoints progress every 25 names so a crash never loses more than a few minutes of work
- Achieved 100% resolution (1,157 / 1,157) after two rounds of override tuning

### 3. Cleaning (`clean_data.py`)
- Merges usage data with stats, separating matched rows from unmatched ones for review rather than silently dropping anything
- Outputs a clean star-schema-ready set of CSVs: `dim_pokemon`, `fact_gen9ou_trend`, `fact_gen_comparison`

### 4. Database (`schema.sql`, `load_to_sql.py`)
- SQL Server star schema: one dimension table (`dim_pokemon`) and two fact tables, with proper foreign keys and indexes
- 1,157 Pokémon · 9,083 trend rows · 2,499 comparison rows, loaded via `pyodbc` + `pandas.to_sql`

### 5. Analysis (`queries.sql`)
14 analytical queries, including:
- Pearson correlation computed from the raw formula (SQL Server has no built-in `CORR()`)
- Month-over-month usage change via `LAG()`
- Type distribution and mono/dual-type comparison
- Generation-over-generation power creep and meta centralization
- Usage volatility (`STDEV`) — most volatile vs. most consistent "staple" Pokémon
- Individual Pokémon tracked across multiple generations

### 6. Dashboard (Power BI)
6 pages combining bar charts, scatter plots, stacked columns, a donut chart, KPI cards, and line charts — see above for details.

---

## 📁 Repo Structure

```
├── scrape_smogon.py       # Smogon usage stats scraper
├── fetch_pokeapi.py       # PokéAPI stats/typing enrichment
├── clean_data.py          # Merge, clean, and shape data for SQL
├── db_connection.py       # SQL Server connection helper
├── load_to_sql.py         # Loads cleaned CSVs into SQL Server
├── schema.sql             # Star schema DDL
├── queries.sql            # 14 analytical queries
├── requirements.txt       # Python dependencies
└── data/
    ├── raw/                # Raw scraped + PokéAPI data
    └── clean/              # Cleaned, SQL-ready CSVs
```

---

## ⚙️ Running This Project

```bash
# 1. Set up environment
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# 2. Scrape and enrich data
python scrape_smogon.py
python fetch_pokeapi.py
python clean_data.py

# 3. Load into SQL Server (requires a local SQL Server instance)
python load_to_sql.py

# 4. Run queries.sql in SSMS, or open the .pbix and point it at your PokemonMeta database
```

**Requirements:** Python 3.10+, SQL Server (Express is fine) with Windows Authentication, ODBC Driver 18, Power BI Desktop.

---

## 📌 Methodology Notes

- Usage % reflects Smogon's Pokémon Showdown ladder data, weighted by player skill (Glicko rating cutoffs) — not official tournament results.
- "Real %" (appeared in battle) vs. "Raw %" (present on team) are distinct metrics in Smogon's data; this project uses Raw % throughout for consistency.
- Peak-popularity months for Gen 6–8 were determined empirically by comparing `Total battles` across multiple candidate months per generation, not assumed from release dates — Gen 6's true peak turned out to be near the *end* of its lifespan, not the beginning.