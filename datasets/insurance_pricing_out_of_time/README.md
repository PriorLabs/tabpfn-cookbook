# Motor insurance policies, 2022–2024

Source: [A detailed dataset of motor insurance policies with coverage-specific financial information](https://data.mendeley.com/datasets/sw4jmdb2sm/1) by Priscila Espinosa, Josep Lledó and David Atance, Mendeley Data, version 1 (2026), DOI [10.17632/sw4jmdb2sm.1](https://doi.org/10.17632/sw4jmdb2sm.1).

Licence: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

`motor_policies_2022_2024.csv.gz` is a copy with these changes:

- It keeps all 354,140 rows and 19 of the 47 columns: the policyholder id, the year, 14 rating factors, and the total exposure, claim count and incurred cost.
- It leaves out the premiums, the claims and costs per coverage, the liability exposure and `policy_status`.
- The separator is a comma instead of a semicolon.

The values are unchanged.

SHA-256: `9450646a4c59455c197c8271b2b2d18fc8c176a9f39805e533a9c037c57462a2`.

The file is the exact data behind the saved outputs of `notebooks/insurance_pricing_out_of_time.ipynb`. To rebuild it from the source, run `scripts/prepare_insurance_data.py`.
