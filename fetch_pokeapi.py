"""
fetch_pokeapi.py

Reads the unique Pokemon names out of the raw Smogon CSVs, normalizes each
name into a PokeAPI-compatible slug, and fetches base stats + typing for
each one from https://pokeapi.co/api/v2/pokemon/{slug}.

Handles the Smogon-name -> PokeAPI-slug mismatch problem:
  - General rules (lowercase, spaces -> hyphens, strip punctuation)
  - A manual override dict for known special cases (regional forms,
    gender forms, Ogerpon masks, etc.)
  - A fallback: if the full name 404s, retry with just the base species
    name (text before the first hyphen)
  - Anything still unresolved gets logged to pokeapi_unresolved.csv
    instead of silently dropped, so it can be reviewed and fixed by hand

Also caches each individual API response as JSON in data/raw/pokeapi_cache/
so re-running the script doesn't re-hit the API for names already fetched.

Output:
  - data/raw/pokeapi_stats.csv       (resolved stats/typing)
  - data/raw/pokeapi_unresolved.csv  (names that couldn't be matched)
"""

import os
import re
import json
import time
import requests
import pandas as pd

RAW_DIR = "data/raw"
CACHE_DIR = "data/raw/pokeapi_cache"
API_BASE = "https://pokeapi.co/api/v2/pokemon"
HEADERS = {"User-Agent": "Mozilla/5.0 (educational data project; contact: student)"}

# Manual overrides for names that don't convert cleanly via simple rules.
# Extend this dict as unresolved names show up in pokeapi_unresolved.csv.
MANUAL_OVERRIDES = {
    "Farfetch'd": "farfetchd",
    "Sirfetch'd": "sirfetchd",
    "Mr. Mime": "mr-mime",
    "Mr. Rime": "mr-rime",
    "Mime Jr.": "mime-jr",
    "Type: Null": "type-null",
    "Flabebe": "flabebe",
    "Nidoran-F": "nidoran-f",
    "Nidoran-M": "nidoran-m",
    "Meowstic-F": "meowstic-female",
    "Indeedee-F": "indeedee-female",
    "Basculegion-F": "basculegion-female",
    "Oinkologne-F": "oinkologne-female",
    "Ogerpon-Wellspring": "ogerpon-wellspring-mask",
    "Ogerpon-Hearthflame": "ogerpon-hearthflame-mask",
    "Ogerpon-Cornerstone": "ogerpon-cornerstone-mask",
    "Necrozma-Dusk-Mane": "necrozma-dusk",
    "Necrozma-Dawn-Wings": "necrozma-dawn",
    "Urshifu-Rapid-Strike": "urshifu-rapid-strike",
    "Zacian-Crowned": "zacian-crowned",
    "Zamazenta-Crowned": "zamazenta-crowned",
    "Aegislash-Blade": "aegislash-blade",
    "Wishiwashi-School": "wishiwashi-school",
    "Minior": "minior-red-meteor",
    "Mimikyu-Busted": "mimikyu-busted",
    "Zygarde-10%": "zygarde-10",
    "Zygarde-Complete": "zygarde-complete",
    # Species where PokeAPI has no bare-name variety - only form-suffixed ones.
    # Confirmed via PokeAPI docs/data for Wormadam, Frillish, Jellicent;
    # the rest follow the same "default variety" pattern.
    "Aegislash": "aegislash-shield",
    "Basculegion": "basculegion-male",
    "Basculin": "basculin-red-striped",
    "Darmanitan": "darmanitan-standard",
    "Darmanitan-Galar": "darmanitan-galar-standard",
    "Dudunsparce": "dudunsparce-two-segment",
    "Eiscue": "eiscue-ice",
    "Enamorus": "enamorus-incarnate",
    "Frillish": "frillish-male",
    "Gourgeist": "gourgeist-average",
    "Indeedee": "indeedee-male",
    "Jellicent": "jellicent-male",
    "Keldeo": "keldeo-ordinary",
    "Lycanroc": "lycanroc-midday",
    "Maushold": "maushold-family-of-four",
    "Meloetta": "meloetta-aria",
    "Meowstic": "meowstic-male",
    "Mimikyu": "mimikyu-disguised",
    "Mimikyu-Totem": "mimikyu-totem-disguised",
    "Morpeko": "morpeko-full-belly",
    "NidoranF": "nidoran-f",
    "NidoranM": "nidoran-m",
    "Oinkologne": "oinkologne-male",
    "Oricorio": "oricorio-baile",
    "Pumpkaboo": "pumpkaboo-average",
    "Pyroar": "pyroar-male",
    "Shaymin": "shaymin-land",
    "Squawkabilly": "squawkabilly-green-plumage",
    "Tatsugiri": "tatsugiri-curly",
    "Thundurus": "thundurus-incarnate",
    "Tornadus": "tornadus-incarnate",
    "Toxtricity": "toxtricity-amped",
    "Wishiwashi": "wishiwashi-solo",
    "Wormadam": "wormadam-plant",
    "Zygarde": "zygarde-50",
}


def normalize_name(name: str) -> str:
    """
    Converts a Smogon-style Pokemon name into a best-guess PokeAPI slug.
    """
    if name in MANUAL_OVERRIDES:
        return MANUAL_OVERRIDES[name]

    n = name.strip().lower()
    n = n.replace("'", "").replace(".", "").replace(":", "").replace("%", "")
    n = n.replace("’", "")
    n = n.replace(" ", "-")
    n = re.sub(r"-+", "-", n)
    n = n.strip("-")
    return n


def get_unique_pokemon_names() -> list[str]:
    """
    Pulls the unique set of Pokemon names across both raw Smogon CSVs.
    """
    names = set()
    for filename in ["raw_gen9ou_trend.csv", "raw_gen_comparison.csv"]:
        path = os.path.join(RAW_DIR, filename)
        if not os.path.exists(path):
            print(f"  [WARN] {path} not found, skipping")
            continue
        df = pd.read_csv(path)
        names.update(df["pokemon"].unique())
    return sorted(names)


def fetch_pokemon_data(slug: str, max_retries: int = 3) -> dict | None:
    """
    Fetches one Pokemon's data from PokeAPI, using a local JSON cache
    to avoid re-fetching names we already have. Retries transient network
    errors (timeouts, connection resets) with increasing backoff before
    giving up on a given slug.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_path = os.path.join(CACHE_DIR, f"{slug}.json")

    if os.path.exists(cache_path):
        with open(cache_path, "r") as f:
            return json.load(f)

    url = f"{API_BASE}/{slug}"

    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code == 200:
                data = resp.json()
                with open(cache_path, "w") as f:
                    json.dump(data, f)
                time.sleep(0.5)  # be polite to PokeAPI
                return data
            elif resp.status_code == 404:
                return None  # genuinely doesn't exist under this slug, don't retry
            else:
                # unexpected status (5xx, rate limit, etc.) - worth a retry
                print(f"    [retry {attempt}/{max_retries}] {slug}: HTTP {resp.status_code}")
        except requests.exceptions.RequestException as e:
            print(f"    [retry {attempt}/{max_retries}] {slug}: {type(e).__name__}")

        if attempt < max_retries:
            time.sleep(2 * attempt)  # backoff: 2s, 4s, ...

    print(f"    [FAILED after {max_retries} attempts] {slug}")
    return None


def extract_relevant_fields(original_name: str, slug_used: str, data: dict) -> dict:
    """
    Pulls out just the fields we care about from a PokeAPI response.
    """
    stats = {s["stat"]["name"]: s["base_stat"] for s in data["stats"]}
    types = [t["type"]["name"] for t in data["types"]]

    return {
        "pokemon": original_name,
        "pokeapi_slug": slug_used,
        "pokeapi_id": data["id"],
        "type1": types[0] if len(types) > 0 else None,
        "type2": types[1] if len(types) > 1 else None,
        "hp": stats.get("hp"),
        "attack": stats.get("attack"),
        "defense": stats.get("defense"),
        "special_attack": stats.get("special-attack"),
        "special_defense": stats.get("special-defense"),
        "speed": stats.get("speed"),
        "base_stat_total": sum(stats.values()),
        "height": data.get("height"),
        "weight": data.get("weight"),
    }


def save_progress(resolved_rows: list[dict], unresolved_rows: list[dict]):
    """
    Writes current progress to disk. Called periodically during the main
    loop (not just at the end) so a crash never loses more than a
    checkpoint interval's worth of work.
    """
    os.makedirs(RAW_DIR, exist_ok=True)

    resolved_df = pd.DataFrame(resolved_rows)
    resolved_df.to_csv(os.path.join(RAW_DIR, "pokeapi_stats.csv"), index=False)

    unresolved_df = pd.DataFrame(unresolved_rows)
    unresolved_df.to_csv(os.path.join(RAW_DIR, "pokeapi_unresolved.csv"), index=False)


def main():
    print("Collecting unique Pokemon names from raw Smogon CSVs...")
    names = get_unique_pokemon_names()
    print(f"Found {len(names)} unique Pokemon names.\n")

    resolved_rows = []
    unresolved_rows = []
    CHECKPOINT_EVERY = 25

    for i, name in enumerate(names, 1):
        slug = normalize_name(name)
        data = fetch_pokemon_data(slug)
        used_slug = slug
        used_fallback = False

        # Fallback: try just the base species name (before first hyphen)
        if data is None and "-" in slug:
            base_slug = slug.split("-")[0]
            data = fetch_pokemon_data(base_slug)
            if data is not None:
                used_slug = base_slug
                used_fallback = True

        if data is not None:
            row = extract_relevant_fields(name, used_slug, data)
            resolved_rows.append(row)
        else:
            unresolved_rows.append({"pokemon": name, "attempted_slug": slug})

        if i % CHECKPOINT_EVERY == 0 or i == len(names):
            save_progress(resolved_rows, unresolved_rows)
            print(f"  {i}/{len(names)} processed... (checkpoint saved: "
                  f"{len(resolved_rows)} resolved, {len(unresolved_rows)} unresolved)")

    print(f"\nResolved: {len(resolved_rows)} / {len(names)}")
    print(f"Unresolved: {len(unresolved_rows)} -> see data/raw/pokeapi_unresolved.csv")
    print(f"Saved stats to data/raw/pokeapi_stats.csv")


if __name__ == "__main__":
    main()