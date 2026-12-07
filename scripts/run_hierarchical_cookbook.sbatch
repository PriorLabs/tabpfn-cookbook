#!/bin/bash
#SBATCH --job-name=hierarchical-tabpfn4
#SBATCH --partition=cpun416mtspot
#SBATCH --cpus-per-task=16
#SBATCH --mem=32G
#SBATCH --time=2-00:00:00
#SBATCH --requeue
set -euo pipefail
cd "${COOKBOOK_REPO:?Set COOKBOOK_REPO}"
: "${TABPFN_TOKEN:?Set TABPFN_TOKEN}"
export OMP_NUM_THREADS=16 OPENBLAS_NUM_THREADS=16 MKL_NUM_THREADS=16
export PYTHONUNBUFFERED=1 MPLBACKEND=module://matplotlib_inline.backend_inline
.venv/bin/python scripts/execute_hierarchical_cookbook.py
.venv/bin/python scripts/convert_to_markdown.py --slug forecast_hierarchical_series
.venv/bin/python scripts/validate.py --all
.venv/bin/python scripts/validate_hierarchical_results.py
git diff --check
