"""Build the data file of the insurance cookbook from its Mendeley Data source.

    uv run --no-project --with "pandas==2.3.3" python scripts/prepare_insurance_data.py
"""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

import pandas as pd

SOURCE = (
    "https://data.mendeley.com/public-files/datasets/sw4jmdb2sm/files/"
    "3dc64675-b6bd-4e8e-bfba-b64e585c6599/file_downloaded"
)
TARGET = (
    Path(__file__).resolve().parent.parent
    / "datasets"
    / "insurance_pricing_out_of_time"
    / "motor_policies_2022_2024.csv.gz"
)
COLUMNS = [
    "insured_id",
    "year",
    "policy_type",
    "business_type",
    "payment_frequency",
    "bonus_score",
    "fuel_type",
    "vehicle_brand",
    "municipality_type",
    "circulation_area",
    "driver_age",
    "vehicle_age",
    "age_driving_licence",
    "vehicle_value",
    "seats",
    "power_to_weight_ratio",
    "total_claims",
    "total_incurred",
    "total_exposure",
]


def main() -> None:
    # The server refuses the default urllib agent.
    raw = pd.read_csv(SOURCE, sep=";", storage_options={"User-Agent": "Mozilla/5.0"})
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    # mtime=0 keeps the archive byte-identical between runs.
    with gzip.GzipFile(TARGET, "wb", compresslevel=9, mtime=0) as archive:
        archive.write(raw[COLUMNS].to_csv(index=False).encode())
    digest = hashlib.sha256(TARGET.read_bytes()).hexdigest()
    print(f"{len(raw):,} rows, {len(COLUMNS)} columns, SHA-256 {digest}")


if __name__ == "__main__":
    main()
