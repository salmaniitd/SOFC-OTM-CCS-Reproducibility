# SOFC–OTM–CCS: fuel-dependent performance and multi-objective optimisation

Computational archive and reproducibility package for the article *Fuel-Dependent Performance and Multi-Objective Optimization of
Carbon-Capturing Solid Oxide Fuel Cell Systems Integrated with Oxygen Transport Membranes* (submitted to *Fuel*).

The study compares methane, biogas and propane in solid oxide fuel cell (SOFC) systems with oxy-fuel CO₂ capture, where oxygen comes
either from an oxygen transport membrane (OTM) or from an external supply. Every case has the same fresh-fuel input of 100 kW (lower
heating value, LHV). The contribution is a constraint-consistent, fuel-dependent comparative assessment. It combines:

- a frozen steady-state 0-D plant model (version **V1.1.0**);
- a 900-case design screen;
- five-seed NSGA-II optimisation under two carbon-activity limits;
- equivalently optimised external-O₂ and OTM architectures;
- corrected techno-economics;
- Morris, Sobol and Monte Carlo analyses;
- independent experimental assessments.

It does not propose a new architecture or transport law.

## Scope

**Fuels.** All three fuels enter at 100 kW LHV:
- methane;
- biogas, as an assumed representative 60/40 mol% CH₄/CO₂ mixture;
- propane, fully pre-reformed.

**Configurations:**

| Configuration | Description |
|---|---|
| C0 | No capture |
| C1 / C1R | External-O₂ oxy-combustion; C1R adds recycle |
| C2–C4 | OTM-based capture |
| C2_AIR_SENS | Compressed-air OTM feed (sensitivity case) |

**Carbon-activity limits:** primary a_C ≤ 0.95; conservative a_C ≤ 0.50.

**Model components:**
- SOFC electrochemistry: KIT stationary model, calibrated on measured same-cell data, using a 1-D equipotential utilisation path.
- Reforming and carbon screening: equilibrium.
- OTM: the unmodified upstream oxygen-membrane-reactor (OMR) code of Bittner et al. (2023).
- Heat integration: temperature-constrained pinch targets with ΔT_min = 20 K.
- Plant-level carbon accounting.

**Objectives:** net electrical efficiency, and the electricity-normalised CO₂ avoidance cost (CCA) against fixed, independently
optimised no-capture reference plants.

## Final results (primary limit a_C ≤ 0.95, final I1 economics)

OTM knee solutions:

| Parameter | Methane | Biogas | Propane |
|---|---:|---:|---:|
| Net electrical efficiency (%) | 68.87 | 65.15 | 66.62 |
| Active OTM area (m²) | 6.30 | 8.13 | 7.05 |
| LCOE (USD/kWh) | 0.1625 | 0.1611 | 0.2348 |
| CCA (USD/t CO₂) | 90.55 | 59.48 | 82.16 |
| Maximum equilibrium carbon activity | 0.9486 | 0.8205 | 0.9490 |
| Supplementary fuel (kW LHV) | 0 | 0 | 0 |
| Recovered heat (kW) | 130.05 | 291.44 | 137.24 |
| Minimum cooling duty (kW) | 34.62 | 32.93 | 34.03 |

Front extremes and knees (Table 7 content). Each cell is external O₂ / OTM:

| Indicator | Methane | Biogas | Propane |
|---|---:|---:|---:|
| Maximum efficiency (%) | 70.90 / 70.35 | 68.27 / 67.48 | 69.26 / 68.26 |
| Minimum CCA (USD/t) | 38.77 / 39.76 | 36.26 / 37.47 | 45.32 / 45.07 |
| Knee efficiency (%) | 68.12 / 68.87 | 65.35 / 65.15 | 66.46 / 66.62 |
| Knee CCA (USD/t) | 78.06 / 90.55 | 59.47 / 59.48 | 72.63 / 82.16 |
| Additional O₂ cost at break-even (USD/t O₂) | 8.30 | 14.07 | 0.00 |

The fronts are **best-known, archive-derived fronts**: they are re-selected from all 345,600 archived evaluations and re-costed under
the final economics. They are not newly optimised and not proven globally optimal.

The knees of the production campaign, as optimised under the original economic convention, had OTM efficiencies of 68.87 % (methane),
64.50 % (biogas) and 66.35 % (propane). Those are the values listed in earlier versions of this repository. They are kept in
`results/optimization/original_campaign/`, and they are the reference designs of the Morris and Sobol analyses. The final biogas and
propane OTM knees are different designs, re-selected from the archive under the final economics.

**Convergence.** The criterion is a hypervolume change of at most 0.5 % over the last 20 generations. It is met by 27 of 30
production runs and 28 of 30 conservative runs.

**Monte Carlo.** Each final knee was evaluated with 512 Latin-hypercube samples.
- Paired probability that the OTM plant has the lower CCA: 0.41 for biogas, 0.04 for methane, 0.43 for propane.
- The final biogas OTM knee is carbon-feasible in 100 % of samples. The fixed biogas reference plant is feasible in only 50 %,
  because of the 50–70 % CH₄ composition range.

All results, including the conservative a_C ≤ 0.50 campaign, are in `results/` and `publication/tables/`.

## Repository organisation

```text
README.md  CITATION.cff  requirements.txt  environment.yml  SHA256SUMS.txt
model/            frozen V1.1.0 model (FROZEN_MANIFEST_V1_1_0_revA.sha256), V8 input workbook, fixed reference plants,
                  pinned upstream OMR with its licence, UQ driver (s14_uq.py), C2_AIR_SENS extension
scripts/          reproduce.py (single entry point), make_figures.py, rederive_fronts.py
results/          baseline/ screening/ optimization/{original_campaign,final_fronts}/ sensitivity/{reference_designs,fixed_design}/
                  uncertainty/ carbon_margin/ diagnostics/ economics/            (see results/README.md)
validation/       same-cell calibration and no-refit benchmarks, cross-cell comparisons, reforming, benchmark-model reproduction
publication/      final tables (CSV + XLSX), figures (PNG + TIFF, 600 dpi) and figure source data
documentation/    REPRODUCIBILITY_MANIFEST.md, AUDIT_REPORT.md, METHODS_AND_CONVENTIONS.md, LIMITATIONS.md,
                  DATA_PROVENANCE.md, CHANGE_REGISTER.md, environment records
legacy/v1.0.8/    original V1.0.8 model, inputs, results and archive check (historical record; not V1.1.0 results)
```

The raw computational archives are distributed as assets of the GitHub release `v1.1.0-repro.1`, because they are too large to keep
in the repository:
- the 60 NSGA-II runs, 280 MB (`SOFC_V110_optimisation_archives.zip`);
- the Morris, Sobol and Monte Carlo sampling matrices, plant caches and outputs, 62 MB (`SOFC_V110_uncertainty_caches.zip`).

Checksums are in `RELEASE_ASSETS_SHA256SUMS.txt`.

## Installation

CPU only; no GPU is used. Tested on Windows and Linux.

```bash
git clone https://github.com/salmaniitd/SOFC-OTM-CCS-Reproducibility.git
cd SOFC-OTM-CCS-Reproducibility
conda env create -f environment.yml        # Python 3.10 + pinned packages
conda activate sofc_otm_ccs_v110
# or, in an existing Python >= 3.10 environment:  python -m pip install -r requirements.txt
```

## Quick start

```bash
python scripts/reproduce.py all
```

This takes about 2–4 minutes on a laptop CPU, runs no optimisation and needs no download. It:

1. checks the package versions, the 13 frozen model files and the repository checksums;
2. re-simulates the fixed reference plants, all 12 final knees and three screening cases with the frozen model, and compares them
   with the archived full-precision values;
3. reconstructs the LCOE and CCA terms;
4. verifies the 3,910 published front points (carbon limit, non-dominance, knee selection);
5. recomputes the Monte Carlo statistics from the archived samples;
6. checks the screening counts.

Results go to `verification_output/verification_summary.csv`. The exit code is non-zero if any check fails.

## Further reproduction

| Command | What it does |
|---|---|
| `python scripts/reproduce.py figures` | Regenerates the numerical figures from repository data (`scripts/make_figures.py`) |
| `python scripts/reproduce.py archives --assets <dir> --rederive` | Verifies the 60 raw archives of the release asset (SHA-256) and re-derives all fronts and knees from 345,600 evaluations, about 2–5 min |
| `python scripts/reproduce.py reforming --agh-file ExperimentalData.tab` | Recomputes the AGH reforming comparison, including the restricted 20-case subset (MAE 12.61 percentage points). The deposit (doi:10.58032/AGH/MVAWHO) is not redistributed here |
| `python scripts/reproduce.py full` | Prints the commands for complete re-execution of the screen and both optimisation campaigns (CPU; recorded wall time per run 0.3–0.7 h for external O₂ and 1.8–3.4 h for OTM on 4 vCPU); nothing is run |

Every manuscript and supplementary table and figure is mapped to its source data, generating script and reproduction command in
[documentation/REPRODUCIBILITY_MANIFEST.md](documentation/REPRODUCIBILITY_MANIFEST.md). Results of the verification are in
[documentation/AUDIT_REPORT.md](documentation/AUDIT_REPORT.md).

## What is what

| Result category | Location | Nature |
|---|---|---|
| Original optimisation campaign outputs | `results/optimization/original_campaign/` and the release asset | As executed: 60 runs, population 48 × 120 generations, seeds 11/23/37/41/53, original economic convention |
| Final archive-derived Pareto fronts and knees | `results/optimization/final_fronts/` | Post-processing of the archived evaluations: final economics, fixed references; not new optimisation |
| Reference-design Morris and Sobol analyses | `results/sensitivity/reference_designs/` | Evaluated at the production-campaign knee designs; original and corrected economics |
| Final-knee Monte Carlo analyses | `results/uncertainty/` | 512 Latin-hypercube samples at each final knee (exact design) |
| Fixed-design sensitivity investigations | `results/sensitivity/fixed_design/` | Economic scenarios, operating sweeps, pressure-loss and installation-convention checks at fixed designs |
| Conservative carbon-margin optimisation | `results/carbon_margin/` | Separate 30-run campaign at a_C ≤ 0.50 |
| Incomplete-reforming diagnostics | `results/diagnostics/prereformer_*` | Pre-reformer and frozen-gas carbon diagnostics at fixed designs |

## Economic conventions

| Parameter | Value |
|---|---|
| Installation multiplier | One common plant-wide multiplier of 1.35 (25 % installation/EPC + 10 % contingency); no separate OTM multiplier (convention I1) |
| Fixed O&M | 3.5 % of installed CAPEX per year |
| Project life | 25 years |
| Discount rate | 8 % |
| Capacity factor | 85 % |
| Stack life | 40,000 operating hours |
| Membrane replacement | Every 6 years |
| External-O₂ electricity | 0.34 kWh/kg O₂ |
| Membrane-cost uncertainty | Triangular 200 / 400 / 2170.17 USD/m² (1900 EUR/m² converted at the ECB 2020 annual average) |

Details and sources are in [documentation/METHODS_AND_CONVENTIONS.md](documentation/METHODS_AND_CONVENTIONS.md).

## Provenance

- **Model.** Frozen model V1.1.0, driver revision A, with amendments A and B. Its 13 files are protected by
  `model/FROZEN_MANIFEST_V1_1_0_revA.sha256`.
- **Production platforms:**
  - local Windows, Python 3.11.9;
  - Kaggle Linux CPU, Python 3.13.18.
  - Both used the same pinned packages. Cross-platform differences are of order 10⁻⁸ to 10⁻⁷ relative; the largest is
    1.7 × 10⁻⁷, in a derived CCA value.
- **Third-party data.** Experimental data come from published sources and keep their own licences. They are redistributed here only
  where the licence permits, and are always cited. See [documentation/DATA_PROVENANCE.md](documentation/DATA_PROVENANCE.md).

## Limitations

The results support comparative system screening, not validated predictions for a commercial plant. In particular:

- steady-state 0-D modelling;
- equilibrium rather than kinetic carbon assessment;
- limited cross-cell electrochemical transferability;
- extrapolation at high fuel utilisation;
- no independent LSF membrane-flux validation at the modelled conditions;
- limited independent propane validation;
- screening-level economics;
- heat-recovery values are conditional thermodynamic targets, not an exchanger network;
- no commercial plant-scale experimental validation.

The full list is in [documentation/LIMITATIONS.md](documentation/LIMITATIONS.md).

## Versions

| Version | Status |
|---|---|
| `legacy/v1.0.8/` (tag `v1.0.8`, branch `v1.0.8-archive`) | Original study; historical record only |
| `model/` V1.1.0 | Frozen model of the revised study |
| Release `v1.1.0-repro.1` | This repository state: final documentation, corrected economic post-processing and verification workflow; the physical model is unchanged |

## Citation and licence

Cite the article and the repository release (see `CITATION.cff`).

The authors have not yet specified a licence for their code and data. Contact the corresponding author of the article about reuse.
Third-party components keep their own licences, notably the upstream OMR code in `model/omr_pinned/LICENSE`, and the cited datasets
listed in `documentation/DATA_PROVENANCE.md`.
