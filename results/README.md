# Results

All files are numerical records produced with the frozen V1.1.0 model. Column names follow the generating scripts.

**Naming conventions in file names and columns:**

| Label | Meaning |
|---|---|
| `ORIGINAL` | Economic convention used during the optimisation campaigns. It applies an OTM installed-cost multiplier of 1.34 *and* the plant-wide 1.35 uplift. |
| `I1` | Final reporting convention: plant-wide 1.35 only. |
| `I2` | Intermediate sensitivity convention. |
| `USD` | Membrane-cost upper bound converted to USD (2170.17 USD/m²). |
| `aC095` / `aC050` | Carbon-activity limit 0.95 / 0.50. |
| `fixed_production` | CCA against the fixed no-capture reference plants in `model/reference_plants.json`. |
| `constraint_consistent_aC050` | CCA against reference plants re-optimised under a_C ≤ 0.50 (`model/reference_plants_aC050.json`); reported separately. |
| `V53` (in some source files) | The production-campaign knee designs before the final archive re-selection. These are the reference designs of the Morris and Sobol analyses. |

**Folders:**

| Folder | Content | Provenance |
|---|---|---|
| `baseline/` | 18 baseline cases (C0–C4 and C2_AIR_SENS, three fuels), V1.1.0 full records, V1.0.8 comparison, conservation audit, economics by convention, common-area cases | Re-simulated with the frozen model; the C2_AIR_SENS cases use `model/extensions/air_sens_plant.py` |
| `screening/` | The original 900-case C2 design screen (same case IDs and inputs as V1.0.8) re-run with V1.1.0, plus comparison with V1.0.8 | Executed; all feasible and infeasible cases retained |
| `optimization/original_campaign/` | Run-level outputs of the 60 NSGA-II runs as executed: convergence histories and statistics, per-run summaries, polish check, original-convention publication tables | Executed (raw evaluations in the release asset) |
| `optimization/final_fronts/` | Best-known archive-derived fronts and knees under I1 economics; archive inventory (60 runs, SHA-256); OTM-vs-external-O₂ comparison; O₂ break-even; seed statistics; re-selection by carbon limit and per-pass U_f | Post-processing of archived evaluations; not new optimisation |
| `sensitivity/reference_designs/` | Morris (μ*, σ) and Sobol (S1, ST) at the production-campaign knee designs, original and corrected economics; uncertainty distributions | Re-assembled from archived matrices and physics caches |
| `sensitivity/fixed_design/` | Economic scenarios; one-at-a-time operating sweeps and biogas-composition margin; pressure-loss allowances; installation-convention and condensate checks | Fixed-design evaluations; no re-optimisation |
| `uncertainty/` | Monte Carlo feasibility and percentiles at every final knee (512 LHS samples each), per-sample file, paired OTM-vs-external-O₂ probabilities, ranking robustness, design traceability | Evaluated at the exact final designs |
| `carbon_margin/` | Conservative a_C ≤ 0.50 campaign: run inventory, convergence, pooled fronts, knees, production-vs-conservative comparison, knee-level UQ and diagnostics | Executed (30 runs) plus post-processing |
| `diagnostics/` | At the final knees: knee details (power, water, carbon balance, purity, capture), heat-integration streams and composite curves, I1 cost and auxiliary breakdowns, pre-reformer and incomplete-reforming diagnostics | Re-simulations of fixed designs |
| `economics/` | Installation conventions, membrane-cost currency resolution (ECB rates), knee cost terms by convention, workbook economic inputs, LCOE term reconstruction, replacement schedule | Post-processing |

**Monte Carlo feasibility.** Capture-plant feasibility (`P_feasible_aC095`, `P_feasible_aC050`) and fixed-reference feasibility
(`P_fixed_reference_PASS`) are reported separately. For biogas, the fixed reference plant fails the carbon screen in 50 % of samples,
those with a CH₄ fraction below 0.60, whatever the capture design.
