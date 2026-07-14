"""
load_to_sql.py

1. Runs schema.sql against the PokemonMeta database to (re)create
   dim_pokemon, fact_gen9ou_trend, and fact_gen_comparison.
2. Loads the cleaned CSVs from data/clean/ into those tables.

Run this AFTER clean_data.py has produced the files in data/clean/.

Requires db_connection.py (get_engine()) to already exist in this folder.
"""

import os
import pyodbc
import pandas as pd
from db_connection import get_engine

CLEAN_DIR = "data/clean"
SCHEMA_FILE = "schema.sql"

# Same connection details as db_connection.py, used here for pyodbc directly
# since running a multi-statement DDL script needs raw execute, not to_sql.
SERVER = "localhost"
DATABASE = "PokemonMeta"


def run_schema_script():
    """
    Executes schema.sql against SQL Server. The script uses 'GO' batch
    separators (standard T-SQL/SSMS convention), which pyodbc doesn't
    understand natively - so we split on GO and execute each batch.
    """
    print("Running schema.sql (creating/recreating tables)...")

    conn_str = (
        f"DRIVER={{ODBC Driver 18 for SQL Server}};"
        f"SERVER={SERVER};DATABASE={DATABASE};"
        f"Trusted_Connection=yes;TrustServerCertificate=yes;"
    )
    conn = pyodbc.connect(conn_str, autocommit=True)
    cursor = conn.cursor()

    with open(SCHEMA_FILE, "r") as f:
        script = f.read()

    batches = [b.strip() for b in script.split("GO") if b.strip()]
    for batch in batches:
        cursor.execute(batch)

    conn.close()
    print("  Schema created.\n")


def load_table(engine, csv_path: str, table_name: str, columns: list[str]):
    """
    Loads a cleaned CSV into a SQL Server table, keeping only the columns
    that actually belong in that table (the clean CSVs carry extra stat
    columns from the merge step that live in dim_pokemon instead).
    """
    df = pd.read_csv(csv_path)
    df = df[columns]
    # The raw/clean CSVs use 'pokemon' as the name column, but the SQL
    # schema uses 'pokemon_name' (to match the dim_pokemon FK) - rename
    # here rather than changing it upstream in every earlier script.
    if "pokemon" in df.columns:
        df = df.rename(columns={"pokemon": "pokemon_name"})
    df.to_sql(table_name, engine, if_exists="append", index=False, schema="dbo")
    print(f"  Loaded {len(df)} rows into {table_name}")


def main():
    run_schema_script()

    engine = get_engine()

    print("Loading dim_pokemon...")
    load_table(
        engine,
        os.path.join(CLEAN_DIR, "dim_pokemon.csv"),
        "dim_pokemon",
        ["pokemon_name", "pokeapi_slug", "type1", "type2", "hp", "attack",
         "defense", "special_attack", "special_defense", "speed",
         "base_stat_total", "height", "weight"]
    )

    print("Loading fact_gen9ou_trend...")
    load_table(
        engine,
        os.path.join(CLEAN_DIR, "fact_gen9ou_trend.csv"),
        "fact_gen9ou_trend",
        ["pokemon", "rank", "usage_pct", "year_month", "cutoff_used"]
    )

    print("Loading fact_gen_comparison...")
    load_table(
        engine,
        os.path.join(CLEAN_DIR, "fact_gen_comparison.csv"),
        "fact_gen_comparison",
        ["pokemon", "generation", "rank", "usage_pct", "year_month",
         "cutoff_used", "format_code_used", "is_peak_month"]
    )

    print("\nDone. All tables loaded into PokemonMeta.")


if __name__ == "__main__":
    main()