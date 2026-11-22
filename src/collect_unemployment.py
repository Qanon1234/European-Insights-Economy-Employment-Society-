"""Collect and prepare Eurostat unemployment rates; no charts or analysis."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import pandas as pd
import requests


ROOT = Path(__file__).resolve().parents[1]
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/une_rt_a"
COUNTRIES = "AT BE BG HR CY CZ DK EE FI FR DE EL HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE EU27_2020".split()
FILTERS = {"format": "JSON", "lang": "EN", "freq": "A", "sex": "T",
           "age": "Y15-74", "unit": "PC_ACT", "time": "2025"}


def categories(payload, dimension):
    index = payload["dimension"][dimension]["category"]["index"]
    return sorted(index, key=index.get) if isinstance(index, dict) else list(index)


def prepare(payload):
    if payload.get("class") != "dataset" or not payload.get("value"):
        raise ValueError("Eurostat did not return a populated JSON-stat dataset.")
    if payload.get("extension", {}).get("id", "").lower() != "une_rt_a":
        raise ValueError("Unexpected dataset.")
    expected = {"freq": ["A"], "sex": ["T"], "age": ["Y15-74"],
                "unit": ["PC_ACT"], "time": ["2025"]}
    if set(payload["id"]) != set(expected) | {"geo"}:
        raise ValueError("Unexpected dimensions.")
    for dimension, selection in expected.items():
        if categories(payload, dimension) != selection:
            raise ValueError(f"Unexpected filter: {dimension}")
    axes = [categories(payload, dim) for dim in payload["id"]]
    if list(map(len, axes)) != payload["size"]:
        raise ValueError("Inconsistent dimension sizes.")

    # JSON-stat uses a flattened table: the last dimension varies fastest.
    def read(field, offset):
        values = payload.get(field, {})
        return values[offset] if isinstance(values, list) else values.get(str(offset))

    records = []
    for offset, coordinates in enumerate(product(*axes)):
        country = dict(zip(payload["id"], coordinates))["geo"]
        if country not in COUNTRIES:
            continue
        value, flag = read("value", offset), read("status", offset)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError("Unemployment rate must be numeric.")
        if value is not None and not 0 <= value <= 100:
            raise ValueError("Unemployment rate is outside 0–100%.")
        if flag is not None and not isinstance(flag, str):
            raise ValueError("Quality flags must be text.")
        records.append({"country": payload["dimension"]["geo"]["category"]["label"][country],
                        "country_code": country, "year": 2025,
                        "unemployment_rate_pct": value, "quality_flag": flag})
    table = pd.DataFrame(records).astype({"country": "string", "country_code": "string",
        "year": "Int64", "unemployment_rate_pct": "Float64", "quality_flag": "string"})
    if table.duplicated(["country_code", "year"]).any():
        raise ValueError("Duplicate country-year observations.")
    return table.sort_values("country_code").reset_index(drop=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Validate a saved raw JSON without API calls.")
    parser.add_argument("--validate-csv", type=Path, help="Compare an existing CSV; requires --input.")
    args = parser.parse_args()
    if args.validate_csv and not args.input:
        parser.error("--validate-csv requires --input")
    if args.input:
        table = prepare(json.loads(args.input.read_text(encoding="utf-8")))
        if args.validate_csv:
            restored = pd.read_csv(args.validate_csv, dtype=table.dtypes.to_dict(),
                                   keep_default_na=False, na_values=[""])
            pd.testing.assert_frame_equal(table, restored)
            print("CSV matches the original Eurostat values and flags.")
        print("Rows:", len(table), "| Missing rates:", int(table.unemployment_rate_pct.isna().sum()))
        return

    params = list(FILTERS.items()) + [("geo", country) for country in COUNTRIES]
    response = requests.get(API, params=params, timeout=(15, 120))
    response.raise_for_status()
    payload = response.json()
    table = prepare(payload)

    # A second official query, without country filters, verifies all selected values and flags.
    verification = requests.get(API, params=FILTERS, timeout=(15, 120))
    verification.raise_for_status()
    pd.testing.assert_frame_equal(table, prepare(verification.json()))
    downloaded = datetime.now(timezone.utc)
    stem = "une_rt_a_unemployment_2025_" + downloaded.strftime("%Y%m%dT%H%M%S%fZ")
    raw_dir = ROOT / "data/raw"
    processed_dir = ROOT / "data/processed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    raw = raw_dir / (stem + ".json")
    check = raw_dir / (stem + ".verification.json")
    csv = processed_dir / (stem + ".csv")
    # Preserve original response bodies and never overwrite earlier downloads.
    for path, content in ((raw, response.content), (check, verification.content)):
        with path.open("xb") as output:
            output.write(content)
    table.to_csv(csv, index=False, na_rep="", encoding="utf-8", mode="x")
    restored = pd.read_csv(csv, dtype=table.dtypes.to_dict(), keep_default_na=False, na_values=[""])
    pd.testing.assert_frame_equal(table, restored)
    report = {
        "rows": len(table), "expected_rows": 28,
        "missing_country_codes": sorted(set(COUNTRIES) - set(table.country_code)),
        "available_years": sorted(table.year.unique().tolist()),
        "missing_rates": table.loc[table.unemployment_rate_pct.isna(), "country_code"].tolist(),
        "duplicate_country_years": int(table.duplicated(["country_code", "year"]).sum()),
        "flag_counts": {str(k): int(v) for k, v in table.quality_flag.dropna().value_counts().items()},
        "flag_labels": payload.get("extension", {}).get("status", {}).get("label", {}),
        "official_api_cross_check": "All returned values and flags match the unfiltered-country query",
        "csv_round_trip": "passed",
    }
    metadata = {
        "dataset_id": "une_rt_a", "dataset_title": payload.get("label"),
        "dataset_url": "https://ec.europa.eu/eurostat/databrowser/view/une_rt_a/default/table?lang=en",
        "source_url": response.url, "verification_source_url": verification.url,
        "downloaded_at_utc": downloaded.isoformat(), "eurostat_updated": payload.get("updated"),
        "filters": FILTERS, "requested_country_codes": COUNTRIES,
        "unit_label": payload["dimension"]["unit"]["category"]["label"]["PC_ACT"],
        "definition": "Unemployed people as a percentage of the labour force aged 15–74, both sexes combined; not a percentage of all residents",
        "period_note": "Annual 2025 data, not a current monthly unemployment estimate",
        "missing_note": "Missing rates stay blank; a blank quality flag means no flag was supplied",
        "files": {"raw": raw.name, "verification": check.name, "processed": csv.name},
        "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (raw, check, csv)},
        "validation": report,
    }
    with (raw_dir / (stem + ".metadata.json")).open("x", encoding="utf-8") as output:
        json.dump(metadata, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(f"Raw response: {raw}\nProcessed CSV: {csv}")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
