"""
clean_data.py

Merges the raw Smogon usage data with the PokeAPI base stats/typing data,
and writes out final clean CSVs shaped to match the SQL schema:

  - dim_pokemon.csv          (one row per Pokemon: stats, typing)
  - fact_gen9ou_trend.csv    (12-month gen9ou usage trend)
  - fact_gen_comparison.csv  (gen6-gen9 peak-month comparison)
  - unmatched_review.csv     (usage rows that couldn't be joined to stats -
                               kept visible instead of silently dropped)

Run this AFTER scrape_smogon.py and fetch_pokeapi.py.
"""

import os
import pandas as pd

RAW_DIR = "data/raw"
CLEAN_DIR = "data/clean"


def load_raw_data():
    trend = pd.read_csv(os.path.join(RAW_DIR, "raw_gen9ou_trend.csv"))
    comparison = pd.read_csv(os.path.join(RAW_DIR, "raw_gen_comparison.csv"))
    stats = pd.read_csv(os.path.join(RAW_DIR, "pokeapi_stats.csv"))
    return trend, comparison, stats


def build_dim_pokemon(stats: pd.DataFrame) -> pd.DataFrame:
    """
    Builds the Pokemon dimension table: one row per unique Pokemon,
    with base stats and typing. Drops PokeAPI's internal id/slug noise
    down to what the dashboard actually needs.
    """
    dim = stats.drop_duplicates(subset=["pokemon"]).copy()
    dim = dim[[
        "pokemon", "pokeapi_slug", "type1", "type2",
        "hp", "attack", "defense", "special_attack", "special_defense",
        "speed", "base_stat_total", "height", "weight"
    ]]
    dim = dim.rename(columns={"pokemon": "pokemon_name"})
    return dim.reset_index(drop=True)


def merge_usage_with_stats(usage_df: pd.DataFrame, stats: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Left-joins a usage table (trend or comparison) with PokeAPI stats on
    the 'pokemon' column. Returns (matched_rows, unmatched_rows) separately
    so unmatched rows are visible for review rather than silently dropped.
    """
    stats_lookup = stats[[
        "pokemon", "type1", "type2", "base_stat_total",
        "hp", "attack", "defense", "special_attack", "special_defense", "speed"
    ]]

    merged = usage_df.merge(stats_lookup, on="pokemon", how="left")

    unmatched_mask = merged["base_stat_total"].isna()
    unmatched = merged[unmatched_mask].copy()
    matched = merged[~unmatched_mask].copy()

    return matched, unmatched


def clean_usage_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Basic dtype/column cleanup shared across both usage tables.
    """
    df["rank"] = df["rank"].astype(int)
    df["usage_pct"] = df["usage_pct"].astype(float)
    df["pokemon"] = df["pokemon"].str.strip()
    return df


def main():
    print("Loading raw data...")
    trend, comparison, stats = load_raw_data()

    print(f"  gen9ou trend rows: {len(trend)}")
    print(f"  gen comparison rows: {len(comparison)}")
    print(f"  pokeapi stats rows: {len(stats)}\n")

    trend = clean_usage_columns(trend)
    comparison = clean_usage_columns(comparison)

    print("Building dim_pokemon...")
    dim_pokemon = build_dim_pokemon(stats)
    print(f"  {len(dim_pokemon)} unique Pokemon\n")

    print("Merging gen9ou trend with stats...")
    trend_matched, trend_unmatched = merge_usage_with_stats(trend, stats)
    print(f"  matched: {len(trend_matched)} / {len(trend)}")
    print(f"  unmatched: {len(trend_unmatched)}\n")

    print("Merging gen comparison with stats...")
    comparison_matched, comparison_unmatched = merge_usage_with_stats(comparison, stats)
    print(f"  matched: {len(comparison_matched)} / {len(comparison)}")
    print(f"  unmatched: {len(comparison_unmatched)}\n")

    all_unmatched = pd.concat([
        trend_unmatched.assign(source_table="gen9ou_trend"),
        comparison_unmatched.assign(source_table="gen_comparison"),
    ], ignore_index=True)

    os.makedirs(CLEAN_DIR, exist_ok=True)

    dim_pokemon.to_csv(os.path.join(CLEAN_DIR, "dim_pokemon.csv"), index=False)
    trend_matched.to_csv(os.path.join(CLEAN_DIR, "fact_gen9ou_trend.csv"), index=False)
    comparison_matched.to_csv(os.path.join(CLEAN_DIR, "fact_gen_comparison.csv"), index=False)
    all_unmatched.to_csv(os.path.join(CLEAN_DIR, "unmatched_review.csv"), index=False)

    print("Saved clean files to data/clean/:")
    print("  - dim_pokemon.csv")
    print("  - fact_gen9ou_trend.csv")
    print("  - fact_gen_comparison.csv")
    print(f"  - unmatched_review.csv ({len(all_unmatched)} rows needing review)")


if __name__ == "__main__":
    main()