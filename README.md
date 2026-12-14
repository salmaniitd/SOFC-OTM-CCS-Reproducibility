# Fuel-dependent SOFC–OTM–CCS reproducibility

Historical steady-state zero-dimensional (0D) model comparing methane, 60/40 biogas and propane at equal 100 kW fresh-fuel LHV input. The integrated framework couples equilibrium reforming, SOFC electrochemistry, thermodynamic carbon activity, upstream oxygen membrane reactor (OMR), oxy-combustion, CO₂ conditioning, heat recovery and techno-economics.

**Scientific status:** This repository archives the original computational study (V1.0.8). Its SOFC/reforming/coking model-development datasets are not independent experimental measurements. The results support comparative model screening, not validated absolute plant predictions or commercial design claims. See [data provenance](docs/DATA_PROVENANCE.md) and [independent benchmark plan](docs/BENCHMARK_PROTOCOL.md).

## Quick start

After cloning, run a dependency-free audit using Python 3:

```bash
python tools/check_archive.py
```

This verifies hashes, 18 baseline cases, 900 screening cases (661 feasible), 67 pooled Pareto points, three knee points, original CCA/efficiency arithmetic and recorded QA gates. It does not execute the physical model.

For full computational reproduction, follow [environment reconstruction](environment/README.md). Then run:

```bash
python tools/check_environment.py
python tools/run_baseline.py --mode SMOKE
```

Use `--mode FULL` only when ready for the original full campaign. The historical serial run took approximately 48 hours. New output is stored in a timestamped `local_runs/` folder; the archive remains untouched. The historical source defaults to FULL when called directly without arguments, so use the safe wrapper. The environment reconstruction and fresh full physics run have not yet been tested on a clean independent machine.

## Archived results

| Original result | Methane | Biogas | Propane |
|---|---:|---:|---:|
| Feasible cases / 300 | 201 | 261 | 199 |
| Knee net electrical efficiency (%) | 41.10 | 39.09 | 39.97 |
| Knee active membrane area (m²) | 16.36 | 12.67 | 26.78 |
| Knee CCA (USD/tCO₂) | 40.48 | 38.90 | 53.12 |

Near-complete CO₂ capture refers to the process stream, not the whole plant. Supplementary heating and its uncaptured emissions remain part of the historical energy and emissions accounting. The original lumped heat recovery does not explicitly resolve heat exchanger temperature matching. These limitations should be addressed in future model development, not concealed by replacing historical results.

## Repository map

- `SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8.py`: immutable historical model.
- `SOFC_External_Data_Robust_V8_0D_READY.xlsx`: exact original model input.
- `results/original/`: archived full results workbook, CSVs, figures and run provenance.
- `environment/`: recorded environment and pinned direct dependencies.
- `tools/`: archive audit, upstream OMR retrieval, environment checks and safe run launcher.
- `docs/`: evidence classification and benchmark development protocol.
- `validation/`: empty independent-dataset register, not a validated data collection.

## Upstream OMR

The original dependency is Bittner et al.'s OMR model (DOI 10.1016/j.memsci.2023.121955). The pinned upstream repository is [KabitGit/Ideal-Equilibrium-Oxygen-Membrane-Reactor](https://github.com/KabitGit/Ideal-Equilibrium-Oxygen-Membrane-Reactor), commit `bfab7f264b9a768532c30353ec63c30a7eba85ed`. The exact pinned `OMR_model.py` was retrieved and its SHA-256 verified against the historical installed module: `2aa3b4494a1451eda8e373ab465ca360dc05a6fd2a278501bd4520ba2d0aee65`. `python tools/install_omr.py` retrieves the same file, refuses a hash mismatch and does not overwrite a different local file. A local copy of the verified file may alternatively be passed to the helper. Upstream licensing is separate from this study's code and data.

## Development policy

Preserve the historical baseline on `main` and tag `v1.0.8`; conduct independent experimental validation and benchmark development on `benchmark-development`. Do not silently refit, relabel synthetic inputs as measurements or overwrite archived findings. Document model changes, independent tests, failures and computational budgets. No new optimization has been executed as part of this repository preparation.

## Citation and reuse

Reference the study's authors and the exact repository commit/tag when using this archive; the manuscript is under review, not represented here as published. The original source/input remain unchanged, with the archived result workbook redacted only for two local path metadata cells. Consult the authors and third-party source terms for redistribution and reuse. Public visibility does not itself grant an open-source or data license.
