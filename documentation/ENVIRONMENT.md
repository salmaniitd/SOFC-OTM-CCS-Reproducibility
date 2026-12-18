# Computational environment

## Requirements

- Python ≥ 3.10 on 64-bit Windows or Linux. CPU only; no GPU code or GPU dependency.
- The packages pinned in `requirements.txt`. These are the versions used for every archived production run.

| Package | Version | Role |
|---|---|---|
| numpy | 2.2.6 | arrays |
| scipy | 1.15.2 | root finding, Latin-hypercube sampling |
| pandas | 2.3.3 | tables |
| cantera | 3.1.0 | chemical equilibrium (GRI-Mech 3.0 thermodynamics) |
| CoolProp | 6.7.0 | water/steam properties |
| pymoo | 0.6.2 | NSGA-II |
| SALib | 1.5.2 | Morris and Sobol sampling and analysis |
| openpyxl | 3.1.5 | reading the input workbook |
| matplotlib | 3.10.9 | figures (verification workflow only) |

All of these have pre-built wheels for Python 3.10 on Windows (win_amd64) and Linux (manylinux x86_64).

## Installation

```bash
conda env create -f environment.yml          # creates "sofc_otm_ccs_v110" (Python 3.10)
conda activate sofc_otm_ccs_v110
```

or, in any Python ≥ 3.10 environment:

```bash
python -m pip install -r requirements.txt
```

## Platforms on which results were produced or verified

| Use | Platform | Python | Packages |
|---|---|---|---|
| Production runs (local) | Windows 11, Intel Core i7-10510U, 32 GB RAM | 3.11.9 | pinned set (`environment/pip_freeze_local_production_py3.11.9.txt`) |
| Production runs (cloud) | Kaggle CPU kernels, Linux, 4 vCPU (Xeon 2.2 GHz), 32 GB RAM | 3.13.18 | pinned set installed over the Kaggle image (`environment/pip_freeze_kaggle_production_py3.13.18.txt`, `environment/kaggle_run_info_example.json`) |
| Verification (`reproduce.py all`) | Windows 11, local | 3.11.9 and 3.10 (clean environment built from `requirements.txt`) | pinned set |
| Continuous integration | GitHub Actions `windows-latest` and `ubuntu-latest` | 3.10.11 (Windows), 3.10.22 (Linux) | `requirements.txt` |

Results of the same evaluation on the two production platforms agree to within about 10⁻⁷ relative. The largest difference observed
at the final knees, 1.7 × 10⁻⁷ in a derived CCA value, comes from a Kaggle-produced archive record. `reproduce.py knees` reports the
maximum relative difference for every knee.

Each NSGA-II generation was evaluated in parallel over the available CPU cores. The wall-clock times recorded in each run's
`run_info.json` (release asset) are:
- 30 external-O₂ runs: 0.33–0.72 h each, local Windows, Python 3.11.9;
- 30 OTM runs: 1.79–3.43 h each, Kaggle 4 vCPU, Python 3.13.18.

Runtime is dominated by Cantera equilibrium and the OMR calculation.

## Determinism

- NSGA-II runs are seeded (11, 23, 37, 41, 53).
- Morris, Sobol and Latin-hypercube samples are seeded.
- The physical model is deterministic.

**Evaluation-order effect.** The model reuses Cantera `Solution` objects within a process (`model/sofc_v110/thermo.py`), and
Cantera's equilibrium solver starts from the object's previous state. Re-simulating a design in a different order or process can
therefore change:
- solver iteration counts (`OMR_evals`, `AOGR_iterations`);
- near-zero closure residuals, at the 10⁻¹² level in absolute terms.

Physical outputs change by at most about 10⁻¹⁰ relative. Between Windows and Linux, the same residuals differ by about 10⁻¹¹ %
in absolute terms. `reproduce.py baseline` and `knees` exclude the counters from the comparison and judge the residuals (element,
mass and energy balance errors) in absolute terms.

**Re-running campaigns.** Re-running a campaign on another platform can produce a different trajectory, because tiny
floating-point differences can change selection ties. Re-deriving the published fronts from the archived evaluations is exact
(`reproduce.py archives --rederive`).
