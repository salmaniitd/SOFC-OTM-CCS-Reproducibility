# Change register: reproducibility closure (release v1.1.0-repro.1)

This register lists the changes from the previous public state of `main` (commit `47f1531`, "Publish frozen V1.1.0 model, reference
inputs and reproducibility instructions") to the reproducibility release.

**Recovery.** The previous state is preserved:
- as tag `archive/pre-v1.1.0-closure` at `47f1531`;
- the original V1.0.8 state remains at tag `v1.0.8` and branch `v1.0.8-archive`.

No history was rewritten.

## What did not change

- **Physical model.** The 13 frozen V1.1.0 files are byte-identical; `model/FROZEN_MANIFEST_V1_1_0_revA.sha256` is unchanged and
  verified. Unchanged elements:
  - model equations;
  - electrochemical calibration;
  - upstream OMR formulation;
  - optimisation bounds, objectives and constraints;
  - economic input values.
- **No new campaigns.** No new optimisation, screening, Morris, Sobol or Monte Carlo campaign was run for this release. The
  verification workflow re-simulates only fixed archived designs (references, knees, 18 baseline cases, 3 screening cases). It
  re-derives fronts and statistics from archived evaluations and samples.
- **V1.0.8 archive.** All V1.0.8 files are unchanged in content (moved to `legacy/v1.0.8/`; see section 1).

## 1. Reorganisation (moves; content unchanged)

| From | To | Reason |
|---|---|---|
| Root V1.0.8 files: model, workbook, `results/original`, `tools`, `docs`, `environment`, `validation`, `SHA256SUMS.txt`; `versions/v1.0.8/README.md` | `legacy/v1.0.8/` | Separate the historical archive from the revised study |
| `versions/v1.1.0/model/` | `model/` | The frozen V1.1.0 model is the repository's main model |
| `versions/v1.1.0/publication_tables/` | `results/optimization/original_campaign/tables_original_convention/` | Byte-identical tables of the production campaign under the original economic convention, kept for transparency |

`legacy/v1.0.8/SHA256SUMS.txt` keeps the original hashes. Four entries were dropped because those repository-infrastructure files no
longer exist at that location: `.gitattributes`, the old workflow, `.gitignore` and the old `README.md`. They remain at tag `v1.0.8`.

## 2. Removed (available in history and at tag `archive/pre-v1.1.0-closure`)

| File | Reason |
|---|---|
| `versions/v1.1.0/data/*.csv` (5 files) | Secondary transcriptions of earlier supplementary tables, under the original economic convention. They are superseded by the complete computed records: production-campaign values are in `results/optimization/original_campaign/`, final values in `results/optimization/final_fronts/`. No computed result was removed. |
| `versions/v1.1.0/README.md`, `versions/v1.1.0/PROVENANCE.md` | Replaced by the root `README.md` and `documentation/` |
| `.github/workflows/archive-check.yml` | Replaced by `.github/workflows/verify.yml`, which runs the V1.1.0 verification and the legacy archive check |

## 3. Added

| Area | Content |
|---|---|
| `model/` | `reference_plants_aC050.json` (constraint-consistent references); `s14_uq.py` (UQ driver used for all Morris, Sobol and Monte Carlo runs); `extensions/air_sens_plant.py` with `AIR_SENS_DRIVER_DIFF.txt` (C2_AIR_SENS case; frozen files untouched) |
| `results/` | Complete numerical records of the revised study, organised by result category (`results/README.md`): baseline (18 cases), 900-case screen, production and conservative campaign outputs, archive-derived final fronts and knees, Morris/Sobol, final-knee Monte Carlo (summary and all 7,168 samples), fixed-design sensitivity, carbon-margin campaign, diagnostics, economics |
| `validation/` | Same-cell calibration and hold-outs, frozen cross-cell comparisons, reforming equilibrium tests (AGH metrics only), benchmark reproductions, evidence register |
| `publication/` | Final tables T01–T21 (CSV and XLSX, with repository source paths), figures F1–F5 (PNG/TIFF, 600 dpi) and figure source data |
| `scripts/` | `reproduce.py` (single verification entry point), `make_figures.py`, `rederive_fronts.py` (fronts, knees and re-selections from the raw archives), `corrected_uq.py` (corrected-economics re-assembly of the sensitivity/uncertainty analyses) |
| `documentation/` | Reproducibility manifest, audit report, methods and conventions, limitations, data provenance, environment, this register, environment records |
| Root | New `README.md`, `CITATION.cff`, `requirements.txt`, `environment.yml`, `SHA256SUMS.txt`, `.gitignore` (TIFF figures no longer ignored; local outputs ignored) |
| CI | `.github/workflows/verify.yml`: Python 3.10 on Ubuntu and Windows, `reproduce.py all` plus the legacy archive check |
| Release assets | `SOFC_V110_optimisation_archives.zip` (60 runs, 345,600 evaluations), `SOFC_V110_uncertainty_caches.zip` (sampling matrices, plant caches, assembled outputs), `RELEASE_ASSETS_SHA256SUMS.txt` |

**Sanitisation.** Text files were sanitised before publication. Absolute local paths were removed from logs and run records;
numerical content was not changed. The archived evaluation files (`all_evaluations.csv`) are byte-identical to the originals, and
their SHA-256 values are recorded in `results/optimization/final_fronts/S29_archive_inventory.csv`.

## 4. Corrected post-processing included (not new optimisation)

These results were produced before this release, during the scientific closure of the revision. Here they are documented and made
verifiable.

- **Final economic convention I1.** One plant-wide installation uplift of 1.35, with no OTM-specific multiplier. The optimisation
  campaigns used the ORIGINAL convention, which applied the OTM multiplier 1.34 in addition to the plant uplift.
- **Membrane-cost currency.** The upper bound of the membrane-cost range, 1900 EUR/m², is converted to 2170.17 USD/m² (ECB 2020).
- **Final fronts.** Re-selected from all 345,600 archived evaluations under I1 economics. Final knees whose design differs from the
  production knee: biogas and propane OTM. They were re-simulated and given their own Monte Carlo analysis (512 samples).
- **Sensitivity and uncertainty.** Morris, Sobol and Monte Carlo statistics were re-assembled under I1/USD from the archived samples
  and plant caches, without re-sampling and without re-simulation.

## 5. Corrections to the previous public description

The previous root README listed V1.1.0 knee efficiencies of the production campaign, including biogas 64.50 % and propane 66.35 %.
The final archive-derived knees are 65.15 % (biogas) and 66.62 % (propane); methane is unchanged at 68.87 %. The README now reports
the final values and explains both sets.
