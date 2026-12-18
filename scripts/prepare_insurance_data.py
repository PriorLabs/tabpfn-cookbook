"""Build the three data files of the insurance cookbook from their public sources.

    uv run --no-project --with "pandas==2.3.3" --with "scikit-learn==1.9.0" --with "rdata==1.1.0" python scripts/prepare_insurance_data.py

Each file has one row per policy: the rating factors, the columns the notebook
splits on, and `years` (exposure), `claims` (number of claims) and `cost`
(claim cost).
"""

from __future__ import annotations

import gzip
import hashlib
import tempfile
from pathlib import Path
from urllib.request import urlretrieve

import pandas as pd
import rdata
from sklearn.datasets import fetch_openml

TARGET = Path(__file__).resolve().parent.parent / "datasets" / "insurance_claim_modeling"
SPAIN_SOURCE = (
    "https://data.mendeley.com/public-files/datasets/sw4jmdb2sm/files/"
    "3dc64675-b6bd-4e8e-bfba-b64e585c6599/file_downloaded"
)
# Mendeley Data refuses clients that do not look like a browser.
BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
BELGIUM_SOURCE = (
    "https://raw.githubusercontent.com/dutangc/CASdatasets/"
    "c86358f9c5439804c5deeabb1f1cee99afe9dec7/data/beMTPL97.rda"
)


def spain() -> pd.DataFrame:
    """Spanish motor portfolio 2022-2024, all coverages: one row per policy and year."""
    raw = pd.read_csv(SPAIN_SOURCE, sep=";", storage_options={"User-Agent": BROWSER})
    raw = raw[raw["total_exposure"] > 0]
    factors = [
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
    ]
    cost = raw["total_incurred"]
    return raw[["insured_id", "year", *factors]].assign(
        years=raw["total_exposure"],
        # A claim that cost nothing does not count.
        claims=raw["total_claims"].where(cost > 0, 0),
        cost=cost,
    )


def france() -> pd.DataFrame:
    """freMTPL2: French motor third-party liability, one row per policy."""
    policies = fetch_openml(data_id=41214, as_frame=True).frame
    paid = (
        fetch_openml(data_id=41215, as_frame=True)
        .frame.groupby("IDpol")["ClaimAmount"]
        .agg(["sum", "size"])
    )
    # 9,116 policies report claims but have no row in the claims table: their cost is unknown.
    policies = policies[(policies["ClaimNb"] == 0) | policies["IDpol"].isin(paid.index)]
    factors = ["VehBrand", "VehGas", "Region", "Area", "DrivAge", "BonusMalus", "VehAge", "VehPower", "Density"]
    table = policies[factors].assign(
        years=policies["Exposure"].clip(upper=1),
        claims=policies["IDpol"].map(paid["size"]).fillna(0).astype(int),
        cost=policies["IDpol"].map(paid["sum"]).fillna(0),
    )
    # OpenML stores the fuel as 'Regular' and 'Diesel', quotes included.
    return table.assign(VehGas=table["VehGas"].astype(str).str.strip("'"))


def belgium() -> pd.DataFrame:
    """beMTPL97: Belgian motor third-party liability 1997, one row per policy."""
    with tempfile.TemporaryDirectory() as folder:
        file, _ = urlretrieve(BELGIUM_SOURCE, Path(folder) / "beMTPL97.rda")  # noqa: S310 (fixed https URL)
        raw = rdata.read_rda(file)["beMTPL97"].rename(columns=str)
    # `sex` is left out: insurers in the EU may not use it for pricing.
    factors = ["coverage", "fuel", "use", "fleet", "ageph", "bm", "power", "agec", "long", "lat"]
    table = raw[["postcode", *factors]].assign(years=raw["expo"], claims=raw["nclaims"], cost=raw["amount"])
    # The source codes the fleet flag as 0 and 1; as text it stays a category.
    return table.assign(fleet=table["fleet"].astype(int).map({0: "no", 1: "yes"}))


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    for build in (spain, france, belgium):
        table = build()
        path = TARGET / f"{build.__name__}.csv.gz"
        # mtime=0 keeps the archive byte-identical between runs.
        with gzip.GzipFile(path, "wb", compresslevel=9, mtime=0) as archive:
            archive.write(table.to_csv(index=False).encode())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f"{path.name}: {len(table):,} rows, {table.shape[1]} columns, {path.stat().st_size / 1e6:.1f} MB, SHA-256 {digest}")


if __name__ == "__main__":
    main()
