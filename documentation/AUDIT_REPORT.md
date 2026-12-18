# Reproducibility audit report (release v1.1.0-repro.1, 2026-12-18)

This report records what was checked before the reproducibility release, how it was checked, and the result. A check is reported as
**PASS** only if it was actually executed. **NOT VERIFIED** means the check could not be performed, and the reason is given. The
machine-readable list is `AUDIT_REPORT.csv`. All automated checks can be repeated with `scripts/reproduce.py`.

## 1. Repository state before the update

| Item | State |
|---|---|
| Remote | `https://github.com/salmaniitd/SOFC-OTM-CCS-Reproducibility` (public) |
| `main` | `47f1531`: frozen V1.1.0 model, reference inputs, original-convention publication tables, transcribed summary tables, V1.0.8 files at the root |
| Other refs | branches `benchmark-development` and `v1.0.8-archive` (both `344f519`); tag `v1.0.8` (`344f519`); no releases; no licence file |
| Gaps found | No raw optimisation archives, screening dataset, Monte Carlo samples, final fronts or corrected economics. The README listed superseded production-knee efficiencies (biogas 64.50 %, propane 66.35 %). No verification workflow for V1.1.0. CI checked only the V1.0.8 archive. TIFF figures excluded by `.gitignore`. |
| Backup before changes | Tag `archive/pre-v1.1.0-closure` → `47f1531` (no history rewriting, no force push) |

## 2. Final baseline reconciliation (primary limit a_C ≤ 0.95, OTM knees, I1 economics)

Each value was re-simulated with the frozen model from the archived knee design (`reproduce.py knees`). The table lists the
re-simulated value rounded as published, the stated target and the agreement with the full-precision archive record.

| Quantity | Methane | Biogas | Propane | Target | Status |
|---|---|---|---|---|---|
| Net electrical efficiency (%) | 68.87 | 65.15 | 66.62 | 68.87 / 65.15 / 66.62 | PASS |
| OTM area (m²) | 6.30 | 8.13 | 7.05 | 6.30 / 8.13 / 7.05 | PASS |
| LCOE (USD/kWh) | 0.1625 | 0.1611 | 0.2348 (0.23475) | 0.1625 / 0.1611 / 0.2348 | PASS |
| CCA (USD/t CO₂) | 90.55 | 59.48 | 82.16 | 90.55 / 59.48 / 82.16 | PASS |
| Max. equilibrium carbon activity | 0.9486 | 0.8205 | 0.9490 | 0.9486 / 0.8205 / 0.9490 | PASS |
| Supplementary fuel (kW) | 0 | 0 | 0 | 0 | PASS |
| Recovered heat (kW) | 130.05 | 291.44 | 137.24 | 130.05 / 291.44 / 137.24 | PASS |
| Minimum cooling duty (kW) | 34.62 | 32.93 | 34.03 | 34.62 / 32.93 / 34.03 | PASS |

The largest relative difference against the archived full-precision records over all 12 knees is 1.7 × 10⁻⁷: propane OTM CCA, from a
record produced on the Linux platform. All other differences are ≤ 1.6 × 10⁻¹¹.

**Campaign settings and economics**, confirmed from archived run records, inputs and cost terms:

| Setting | Value | Evidence | Status |
|---|---|---|---|
| Fuel input | 100 kW LHV | baseline and knee re-simulations | PASS |
| Screening | 900 cases (469 infeasible, 431 PASS) | `reproduce.py screening` | PASS |
| NSGA-II | population 48 × 120 generations; seeds 11/23/37/41/53; carbon limits 0.95 and 0.50 | 60 `run_info.json` records; archive inventory | PASS |
| Runs and evaluations | 60 runs, 345,600 evaluations | SHA-256 of all 60 archives | PASS |
| Monte Carlo | 512 Latin-hypercube samples per final knee (14 designs) | `reproduce.py uncertainty` | PASS |
| Installation multiplier | CAPEX / direct CAPEX = 1.35 at all 36 knee × convention rows. The I1 OTM direct cost equals the ORIGINAL value divided by 1.34, so the 1.35 uplift is not duplicated for the OTM. | `publication/tables/T20_final_knee_cost_terms.csv` | PASS |
| Fixed O&M | 3.5000 % of CAPEX at every knee | `reproduce.py knees` | PASS |
| Life, discount rate, capacity factor, stack life, membrane life, external O₂ | 25 y; 8 %; 85 %; 40,000 h; 6 y; 0.34 kWh/kg O₂ | workbook inputs; uncertainty parameter modes | PASS |
| Membrane-cost currency | 1900 EUR/m² × 1.1421961089 (ECB 2020) = 2170.17 USD/m² | ECB series in `results/economics/`; re-assembly uses this bound | PASS |

## 3. Forensic verification

**Final run.** The final run of every verification command, with the release scripts, gave 70 PASS, 0 FAIL and 2 INFO.
- Command: `reproduce.py all figures reforming archives uqcaches --rederive`.
- Platform: Windows 11, Python 3.11.9, pinned packages.
- The 2 INFO items are the biogas feasibility distinction and the screening carbon-limit table.

Every check is listed in `AUDIT_REPORT.csv`.

| # | Check | Method | Result |
|---|---|---|---|
| 1 | Frozen model integrity | SHA-256 of the 13 frozen files | PASS (13/13) |
| 2 | Package versions | installed versions against the pins | PASS |
| 3 | Fixed reference plants | re-simulated C0 references | PASS (≤ 3 × 10⁻¹³) |
| 4 | 18 baseline cases (Tables 4(a), 4(b); Figs. 5, 6) | re-simulated; 1,461 archived outputs compared; I1 and ORIGINAL LCOE | PASS (≤ 3.1 × 10⁻¹⁰) |
| 5 | C2_AIR_SENS extension | extension vs frozen model on the 15 other baseline cases | PASS (identical) |
| 6 | 12 final knees (Tables 1, 6) | re-simulated; I1 LCOE/CCA; cost terms; T04 rounding | PASS (≤ 1.7 × 10⁻⁷) |
| 7 | Published fronts (3,910 points) | carbon limit, non-dominance, knee rule, summary, counts 1,453 / 1,229 / 1,228 | PASS |
| 8 | Raw archives (release asset) | 60 SHA-256; feasibility re-derived (0 mismatches); 148 invalid / 703 duplicates / 312,383 / 145,976 eligible; original LCOE reproduced (1.1 × 10⁻¹⁵) | PASS |
| 9 | Front re-derivation | 18 fronts, 30 carbon-limit and 18 U_f re-selections from 345,600 evaluations: counts and knee designs identical | PASS (≤ 1.9 × 10⁻¹⁶) |
| 10 | Monte Carlo statistics | recomputed from 7,168 archived samples | PASS (1.4 × 10⁻¹⁴) |
| 11 | Morris, Sobol and Monte Carlo re-assembly | from archived samples and plant caches (release asset), ORIGINAL and I1/USD: 768 Morris and 768 Sobol indices, 7,168 samples | PASS (≤ 1.8 × 10⁻¹⁶) |
| 12 | Screening | 900 status counts; 3 cases re-simulated | PASS |
| 13 | Publication tables | 22 present; T03, T04 and T13 against their sources | PASS |
| 14 | AGH restricted reforming subset | recomputed from the deposit file: n = 20 (T ≥ 650 °C, 5.03 g Ni), methane-conversion MAE 12.612 pp; all 109 valid rows 57.35 pp | PASS (needs the external file) |
| 15 | Biogas feasibility distinction | capture-plant feasibility 1.000 at the final biogas OTM knee; fixed-reference feasibility 0.500, reported separately | PASS (preserved) |
| 16 | Legacy V1.0.8 archive | `legacy/v1.0.8/tools/check_archive.py` | PASS |
| 17 | Figures | all numerical figures regenerated from repository data. Regenerated source data are identical to the published figure source data (F1, F3, F4). | PASS |
| 18 | Python 3.10 on Windows | clean local environment built from `requirements.txt` (Python 3.10.20): `reproduce.py all figures`; GitHub Actions `windows-latest` (Python 3.10.11) | PASS (62 PASS, 0 FAIL in both) |
| 19 | Linux | GitHub Actions `ubuntu-latest`, Python 3.10.22: `reproduce.py all`, `figures`, legacy archive check | PASS (62 PASS, 0 FAIL; baseline ≤ 2.7 × 10⁻¹⁰, knees ≤ 1.7 × 10⁻⁷) |

## 4. Manuscript cross-check

The numbers printed in the latest manuscript revision were compared one by one with the repository source data, to half a unit of
the last printed digit:

| Item | Values compared | Consistent | Differences |
|---|---|---|---|
| Table 1 | 36 | 36 | 0 |
| Table 4(a) | 141 (+3 dashes) | 139 | 2 |
| Table 4(b) | 150 | 150 | 0 |
| Table 5, present-study rows | 12 | 12 | 0 |
| Table 6 | 93 | 92 | 1 |
| Table 7 | 33 | 33 | 0 |
| Section 3.4 statements (Fig. 9, Monte Carlo, conservative limit) | 43 | 43 | 0 |

The three differences are in the last printed digit and come from double rounding:

| Location | Printed | Source value | Correctly rounded |
|---|---|---|---|
| Table 4(a), methane C3 dry CO₂ purity | 98.69 | 98.6848 | 98.68 |
| Table 4(a), methane C4 dry CO₂ purity | 98.69 | 98.6848 | 98.68 |
| Table 6, propane current density (A cm⁻²) | 0.2725 | 0.272448 | 0.2724 |

No other differences were found. The Table 4(a) LCOE column matches the final I1 convention in 18/18 cases (the ORIGINAL convention
in only 6/18), confirming that the manuscript uses the final economics.

## 5. Not verified, or limited

| Item | Status | Reason |
|---|---|---|
| Author workstation environment (conda `sofc_ccs`, Python 3.10.21, 128 GB RAM, RTX 4060) | NOT VERIFIED | Not available to the audit. Verification used Windows 11 (i7-10510U, 32 GB) with Python 3.11.9 and a clean Python 3.10.20 environment, plus CI. No GPU code is used. |
| Complete re-execution of the screen and the 60 optimisation runs | NOT PERFORMED (by design) | No new campaigns were run. The exact commands are documented (`reproduce.py full`). Archived runs are verified by SHA-256 and by exact re-derivation. |
| Same-cell calibration, cross-cell predictions, Tamburrano reforming comparison | NOT RE-RUN | Archived outputs. Calibration scripts are not part of this package. The underlying data are cited and, where licensed, included. |
| Fixed-design sensitivity files (scenarios, sweeps, pressure loss), stream tables, cost breakdowns | NOT RE-RUN | Archived outputs of fixed-design re-simulations. The model and designs needed to regenerate them are included. |
| Manuscript artwork | DATA-LEVEL ONLY | The published artwork is not byte-identical to repository renderings. Its numerical content is traceable and regenerable. |
| AGH deposit licence | NOT VERIFIABLE | The deposit landing page and API did not state a licence, so raw rows are not redistributed. Metrics and the recomputation script are provided. |

## 6. Privacy and licensing review

**Excluded material.** The repository and the release assets contain no:
- manuscript files;
- reviewer reports or response letters;
- supervisor correspondence;
- e-mail addresses or credentials;
- local absolute paths;
- copyrighted literature PDFs.

**Scan.** Every text file was scanned for private path fragments, e-mail domains, credential patterns, reviewer and correspondence
keywords, and platform account names, with zero findings. All 180 archived NumPy arrays are plain float64 (no pickled objects).

**Third-party licences.** The upstream OMR code keeps its Apache-2.0 licence. Third-party datasets are included only where their
licence permits (CC BY 4.0 / CC BY), with attribution (`DATA_PROVENANCE.md`).

**Repository licence.** None has been granted yet; this is an author decision.
