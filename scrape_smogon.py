"""
scrape_smogon.py

Scrapes Smogon usage stats (plain-text .txt files, not HTML) for:
  1. gen9ou trend data: July 2025 - June 2026 (12 months)
  2. gen6ou / gen7ou / gen8ou / gen9ou comparison snapshot (most recent month each)

Output: two raw CSVs in ./data/raw/
  - raw_gen9ou_trend.csv
  - raw_gen_comparison.csv

These are RAW extracts only - no cleaning happens here. Cleaning/normalization
happens in a separate step (clean_data.py) before loading to SQL Server.
"""

import re
import time
import os
import requests
import pandas as pd

BASE_URL = "https://www.smogon.com/stats"
OUTPUT_DIR = "data/raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (educational data project; contact: student)"}

# Matches a data row like: | 1    | Great Tusk         | 32.82993% | 433977 | 28.274% | ...
ROW_PATTERN = re.compile(r"^\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*([\d.]+)%")

# Matches the "Total battles: 767456" header line
TOTAL_BATTLES_PATTERN = re.compile(r"Total battles:\s*(\d+)")


def fetch_stats_file(year_month: str, format_code: str, cutoff: str) -> str | None:
    """
    Fetch one Smogon stats .txt file. Returns raw text, or None if not found.
    Example URL: https://www.smogon.com/stats/2026-06/gen9ou-1695.txt
    """
    url = f"{BASE_URL}/{year_month}/{format_code}-{cutoff}.txt"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    if resp.status_code == 200:
        return resp.text
    return None


def fetch_with_fallback(year_month: str, format_code: str, cutoffs: list[str]) -> tuple[str | None, str | None]:
    """
    Try a list of cutoffs in priority order (e.g. ["1695", "1630", "1500", "0"]).
    Some older months may not have every cutoff generated.
    Returns (raw_text, cutoff_used) or (None, None) if nothing found.
    """
    for cutoff in cutoffs:
        text = fetch_stats_file(year_month, format_code, cutoff)
        if text is not None:
            return text, cutoff
    return None, None


def parse_usage_file(raw_text: str) -> pd.DataFrame:
    """
    Parses a Smogon usage .txt file into a DataFrame with columns:
    rank, pokemon, usage_pct
    """
    rows = []
    for line in raw_text.splitlines():
        match = ROW_PATTERN.match(line.strip())
        if match:
            rank, pokemon, usage_pct = match.groups()
            rows.append({
                "rank": int(rank),
                "pokemon": pokemon.strip(),
                "usage_pct": float(usage_pct)
            })
    return pd.DataFrame(rows)


def get_month_range(start: str, end: str) -> list[str]:
    """
    Generates a list of 'YYYY-MM' strings from start to end, inclusive.
    """
    months = pd.period_range(start=start, end=end, freq="M")
    return [str(m) for m in months]


def get_total_battles(year_month: str, format_code: str, cutoff: str = "0") -> int | None:
    """
    Fetches just the 'Total battles: N' header line for a given month/format,
    without parsing the full usage table. Uses the '0' (unweighted) cutoff,
    since that always exists and reflects the full ladder population size -
    the most honest measure of how popular a format was that month.
    Returns None if the file doesn't exist for that month.
    """
    raw_text = fetch_stats_file(year_month, format_code, cutoff)
    if raw_text is None:
        return None
    match = TOTAL_BATTLES_PATTERN.search(raw_text)
    return int(match.group(1)) if match else None


def find_peak_month(format_code: str, candidate_months: list[str], format_code_fallback: str | None = None) -> tuple[str | None, int | None, str | None]:
    """
    Checks 'Total battles' across a list of candidate year-months for a given
    format (e.g. 'gen6ou') and returns the (month, battle_count, format_code_used)
    with the highest total - i.e. the real peak-popularity month, not a guess.

    format_code_fallback: an older/alternate format code to try if the primary
    one returns no data. This exists because Smogon didn't use the 'genN' prefix
    before Gen 7 launched (when multiple generations first needed distinguishing) -
    files from 2014-2016 are just named 'ou-0.txt', not 'gen6ou-0.txt'.
    """
    print(f"  Finding peak month for {format_code} among {len(candidate_months)} candidates...")
    best_month, best_count, best_code = None, -1, None

    for year_month in candidate_months:
        count = get_total_battles(year_month, format_code)
        code_used = format_code

        if count is None and format_code_fallback:
            count = get_total_battles(year_month, format_code_fallback)
            code_used = format_code_fallback

        if count is None:
            print(f"    {year_month}: [no data]")
            continue

        label = f"{code_used}" if code_used != format_code else ""
        print(f"    {year_month}: {count:,} total battles" + (f"  (using '{code_used}')" if label and code_used != format_code else ""))
        if count > best_count:
            best_month, best_count, best_code = year_month, count, code_used
        time.sleep(1)  # be polite to Smogon's server

    if best_month:
        print(f"  -> Peak: {best_month} ({best_count:,} battles, format_code='{best_code}')\n")
    else:
        print(f"  -> No valid data found for {format_code}\n")
    return best_month, best_count, best_code


# Candidate months to check per generation, spanning each generation's
# "current gen" lifespan (roughly release date -> next gen's release date).
# Gen 6 is capped at Nov 2014 since that's the earliest month Smogon's
# downloadable archive covers (true launch-month peak, ~2.8M battles in
# Jan 2014, isn't available as a scrapable .txt file).
GENERATION_CANDIDATES = {
    "gen6ou": ["2014-11", "2014-12", "2015-01", "2015-03", "2015-06", "2015-09",
               "2015-12", "2016-03", "2016-06", "2016-09", "2016-10", "2016-11"],
    "gen7ou": ["2016-12", "2017-01", "2017-03", "2017-06", "2017-09", "2018-01"],
    "gen8ou": ["2019-12", "2020-01", "2020-03", "2020-06", "2020-09", "2021-01"],
    "gen9ou": ["2022-12", "2023-01", "2023-03", "2023-06", "2023-09", "2024-01"],
}

# Fallback format code for generations whose early months predate the
# 'genN' naming convention (introduced when Gen 7 launched and Smogon needed
# to distinguish multiple simultaneously-tracked generations for the first
# time). Before that, the current gen's tier was just named 'ou', 'uu', etc.
FORMAT_CODE_FALLBACK = {
    "gen6ou": "ou",
}


def scrape_gen9ou_trend():
    """
    Pulls gen9ou usage stats for July 2025 - June 2026.
    OU uses the 1695 cutoff as its 'standard skilled player' baseline;
    falls back to 1630/1500/0 if a given month is missing that file.
    """
    print("Scraping gen9ou trend data (2025-07 to 2026-06)...")
    months = get_month_range("2025-07", "2026-06")
    all_rows = []

    for year_month in months:
        raw_text, cutoff_used = fetch_with_fallback(
            year_month, "gen9ou", cutoffs=["1695", "1630", "1500", "0"]
        )
        if raw_text is None:
            print(f"  [MISSING] {year_month} - no file found, skipping")
            continue

        df = parse_usage_file(raw_text)
        df["year_month"] = year_month
        df["cutoff_used"] = cutoff_used
        all_rows.append(df)
        print(f"  [OK] {year_month} (cutoff={cutoff_used}, {len(df)} pokemon)")
        time.sleep(1)  # be polite to Smogon's server

    result = pd.concat(all_rows, ignore_index=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, "raw_gen9ou_trend.csv")
    result.to_csv(out_path, index=False)
    print(f"Saved {len(result)} rows to {out_path}\n")
    return result


def scrape_gen_comparison():
    """
    Finds the real peak-popularity month for gen6ou, gen7ou, gen8ou, gen9ou
    (by checking Total battles across each generation's candidate months),
    then pulls the full usage snapshot for each generation's peak month.
    """
    print("Scraping gen6-gen9 OU comparison snapshot (peak months)...\n")

    # cutoff priority per format (OU uses 1695 as "standard" from gen7 onward;
    # gen6 uses 1630 - and pre-2016 'ou' files use the same cutoff scheme)
    cutoff_priority = {
        "gen6ou": ["1630", "1500", "0"],
        "ou": ["1630", "1500", "0"],
        "gen7ou": ["1695", "1630", "1500", "0"],
        "gen8ou": ["1695", "1630", "1500", "0"],
        "gen9ou": ["1695", "1630", "1500", "0"],
    }

    peak_months = {}
    for format_code, candidates in GENERATION_CANDIDATES.items():
        fallback = FORMAT_CODE_FALLBACK.get(format_code)
        peak_month, peak_battles, code_used = find_peak_month(format_code, candidates, fallback)
        peak_months[format_code] = {"month": peak_month, "battles": peak_battles, "code_used": code_used}

    print("Peak months found:")
    for format_code, info in peak_months.items():
        if info["month"]:
            print(f"  {format_code}: {info['month']} ({info['battles']:,} battles, format_code='{info['code_used']}')")
        else:
            print(f"  {format_code}: no data found in candidate months")
    print()

    all_rows = []
    for format_code, info in peak_months.items():
        year_month = info["month"]
        code_used = info["code_used"]
        if year_month is None:
            print(f"  [SKIP] {format_code} - no peak month found")
            continue

        raw_text, cutoff_used = fetch_with_fallback(
            year_month, code_used, cutoff_priority[code_used]
        )
        if raw_text is None:
            print(f"  [MISSING] {format_code} {year_month} - file vanished on full fetch, skipping")
            continue

        df = parse_usage_file(raw_text)
        df["generation"] = format_code.replace("ou", "")
        df["year_month"] = year_month
        df["cutoff_used"] = cutoff_used
        df["format_code_used"] = code_used
        df["is_peak_month"] = True
        all_rows.append(df)
        print(f"  [OK] {format_code} peak={year_month} (format_code='{code_used}', cutoff={cutoff_used}, {len(df)} pokemon)")
        time.sleep(1)

    result = pd.concat(all_rows, ignore_index=True)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, "raw_gen_comparison.csv")
    result.to_csv(out_path, index=False)
    print(f"Saved {len(result)} rows to {out_path}\n")
    return result


if __name__ == "__main__":
    scrape_gen9ou_trend()
    scrape_gen_comparison()
    print("Done. Raw files are in data/raw/")