# Motor insurance portfolios for the insurance cookbook

Three public portfolios, one file each, in the same shape: one row per policy with its rating factors and three columns.

- `years`: the exposure, in years of cover.
- `claims`: the number of claims.
- `cost`: the claim cost, as recorded. No cap and no transform.

To rebuild the files from their sources, run `scripts/prepare_insurance_data.py`. They are the exact data behind the saved outputs of `notebooks/insurance_claim_modeling.ipynb`.

## `spain.csv.gz`

Source: [A detailed dataset of motor insurance policies with coverage-specific financial information](https://data.mendeley.com/datasets/sw4jmdb2sm/1) by Priscila Espinosa, Josep Lledó and David Atance, Mendeley Data, version 1 (2026), DOI [10.17632/sw4jmdb2sm.1](https://doi.org/10.17632/sw4jmdb2sm.1). Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

Changes:

- It keeps the 354,091 of 354,140 rows with an exposure above zero, and 19 of the 47 columns: the policyholder id, the year, 14 rating factors, and the total exposure, claim count and incurred cost.
- It leaves out the premiums, the claims and costs per coverage, the liability exposure and `policy_status`.
- `total_exposure`, `total_claims` and `total_incurred` are renamed to `years`, `claims` and `cost`. A claim with no cost is not counted in `claims`.

SHA-256: `f5728b1d6b6e8e1d73c2f6ef5a0edccf35f2322a41036a9dfcdf8e587d7c1261`.

## `france.csv.gz`

Source: freMTPL2freq and freMTPL2sev from the CASdatasets collection by Christophe Dutang and Arthur Charpentier, as published on OpenML: [41214](https://www.openml.org/d/41214) and [41215](https://www.openml.org/d/41215). Licence on OpenML: [CC0](https://creativecommons.org/publicdomain/zero/1.0/).

Changes:

- The two tables are joined: `cost` is the sum of a policy's claim amounts and `claims` is their number.
- It keeps 668,897 of 678,013 policies. The other 9,116 report claims but have no row in the claims table, so their cost is unknown.
- `Exposure` is cut off at one year and renamed to `years`.
- It keeps the nine rating factors and leaves out the policy id. The quotes around the `VehGas` values are removed.

SHA-256: `73cf61a40722cd043be66eeaac09dd0eb5377f22cd0a59f561fca74f03224bcb`.

## `belgium.csv.gz`

Source: beMTPL97 from the [CASdatasets](https://github.com/dutangc/CASdatasets) R package by Christophe Dutang and Arthur Charpentier, read from the package's repository at commit `c86358f`. Licence of the package: GPL (>= 2). The same collection is deposited at Recherche Data Gouv, DOI [10.57745/P0KHAG](https://doi.org/10.57745/P0KHAG), under the [Etalab Open Licence 2.0](https://spdx.org/licenses/etalab-2.0.html); this file was not taken from that deposit.

Changes:

- It keeps all 163,212 policies and 14 of the 18 columns: the postcode, ten rating factors, and the exposure, claim count and claim amount.
- It leaves out the policy id, `sex`, and `claim` and `average`, which are derived from the claim count and amount.
- `expo`, `nclaims` and `amount` are renamed to `years`, `claims` and `cost`.
- `fleet` is written as `yes` and `no` instead of 1 and 0.

SHA-256: `cda4a089c54f08152fe33620977bee763f141a51b252554a1590b640d47f92de`.
