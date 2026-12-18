# Methods and conventions

This file summarises the conventions that the stored results depend on. Equations and their justification are in the article and its
supplementary material.

## 1. Model

**Frozen model:** `SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0`, driver revision A with amendments A and B. The 13 files are listed in
`model/FROZEN_MANIFEST_V1_1_0_revA.sha256`. `python scripts/reproduce.py check` verifies them.

| Component | Treatment |
|---|---|
| Fuels | Methane, biogas (60/40 mol% CH₄/CO₂, an assumed representative composition), propane. 100 kW LHV fresh-fuel input in every case. |
| Electrochemistry | KIT stationary loss model (Leonide 2010) with cell-level scale factors calibrated on measured data only (Del Zotto et al. 2021). H₂-equivalent anode diffusion. Equipotential 1-D lumping along the fuel-utilisation coordinate. The local reversible voltage uses the equilibrated anode gas. |
| Reforming | Pre-reformer and anode-inlet gas at chemical equilibrium (Cantera 3.1.0, GRI-Mech 3.0 species thermodynamics). Propane is fully pre-reformed. |
| Carbon screen | Equilibrium carbon activity a_C at the pre-reformer outlet and anode inlet. Primary limit 0.95, conservative limit 0.50. |
| OTM | Unmodified upstream OMR code (Bittner et al. 2023, pinned commit `bfab7f2`, `model/omr_pinned/`). LSF50 conductivity σ(T). |
| Heat integration | Temperature-constrained pinch targeting with ΔT_min = 20 K. Hot/cold utility targets are obtained from the composite curves. A heat deficit is met with supplementary fuel. |
| Capture | Oxy-combustion of anode off-gas, condensation, CO₂ compression to the final pressure. Plant-level capture accounts for supplementary-fuel CO₂. |
| Configurations | C0 no capture; C1 external O₂; C2 OTM; C3/C4 OTM with recycle variants; C2_AIR_SENS compressed-air OTM feed, implemented as a driver extension (`model/extensions/air_sens_plant.py`) without changing frozen files. |

## 2. Optimisation

| Item | Value |
|---|---|
| Algorithm | NSGA-II (pymoo 0.6.2), population 48, 120 generations |
| Seeds | 11, 23, 37, 41, 53 |
| Campaigns | Production (a_C ≤ 0.95): 3 fuels × 2 architectures (external O₂ "EXT", OTM) × 5 seeds = 30 runs. Conservative (a_C ≤ 0.50, fixed-reference CCA): 30 runs. Total 60 runs, 345,600 evaluations. |
| Objectives | Maximise net electrical efficiency; minimise CCA against fixed, independently optimised no-capture reference plants (`model/reference_plants.json`) |
| Decision variables and bounds | Supplementary Table S23; `results/diagnostics/knee_details/decision_variables.csv` |
| Convergence criterion | Hypervolume change ≤ 0.5 % over the last 20 generations (27/30 production, 28/30 conservative) |
| Knee rule | Maximum perpendicular distance to the line joining the extreme points of the min–max normalised front |

**Front derivation (`scripts/rederive_fronts.py`, port of the archived post-processing):**

1. Re-derive feasibility from the archived columns.
2. Remove 148 invalid rows and 703 duplicate rows; duplicates are resolved in favour of production runs.
3. Re-cost every evaluation under the selected economic convention.
4. Pool all eligible evaluations of a fuel and architecture: 312,383 eligible at a_C ≤ 0.95 and 145,976 at a_C ≤ 0.50.
5. Extract the non-dominated set: 1,453 points (a_C ≤ 0.95), 1,229 (a_C ≤ 0.50, fixed reference) and 1,228 (a_C ≤ 0.50,
   constraint-consistent reference).
6. Select the knees.

Fronts are therefore archive-derived best-known fronts. Some final knees originate from the conservative campaign when they also
satisfy a_C ≤ 0.95; for example, the biogas OTM knee is from seed 23 of the conservative campaign. The source run and row of every
knee are recorded in `S29_final_knees.csv`.

## 3. Economics

| Parameter | Value | Source / note |
|---|---|---|
| Installation | One plant-wide uplift 1.35 = 1 + 0.25 installation/EPC + 0.10 contingency. No separate OTM multiplier (final convention **I1**). | `results/economics/A1_installation_conventions.csv`. The optimisation campaigns used the ORIGINAL convention: OTM direct cost × 1.34 and then the plant uplift, an effective 1.809 on the OTM. I2 = 1.474 is a sensitivity. |
| Fixed O&M | 3.5 % of installed CAPEX per year | verified at every knee (`reproduce.py knees`) |
| Variable O&M | 5 USD/MWh net | workbook |
| Project life / discount rate / capacity factor | 25 y / 8 % / 85 % | workbook |
| Stack | 1200 USD/kW, lifetime 40,000 operating hours, replacement 60 % of initial cost | workbook. Replacement schedule: `results/economics/S20_B3_replacement_schedule.csv` |
| OTM membrane | 400 USD/m² (mode). Triangular uncertainty 200 / 400 / 2170.17 USD/m². Replacement every 6 years. | The 1900 EUR/m² upper bound is converted at the ECB 2020 annual average 1.1421961089 USD/EUR (`results/economics/A2_membrane_cost_currency_resolution.csv`) |
| External O₂ | 0.34 kWh/kg O₂ electricity; no ASU capital | break-even analysis: `S29_O2_breakeven_I1.csv` |
| Fuel prices (LHV) | Methane 10, biogas 8, propane 22 USD/GJ | workbook |
| CO₂ transport and storage | 15 USD/t | workbook |
| CCA | (LCOE_capture − LCOE_ref) / (e_ref − e_capture), per kWh of net electricity. References are the fixed minimum-LCOE C0 plants of each fuel. | constraint-consistent a_C ≤ 0.50 references are reported separately (`model/reference_plants_aC050.json`, Table T11) |

All economic inputs read by the model are listed in `results/economics/S20_B3_workbook_economic_inputs.csv`. The LCOE terms are
reconstructed in `S20_B3_LCOE_term_reconstruction.csv`.

## 4. Sensitivity and uncertainty

| Analysis | Design points | Samples | Files |
|---|---|---|---|
| Morris (μ*, σ) | Production-campaign (reference) knees, 6 designs | 20 trajectories, 4 levels, per design (SALib 1.5.2) | `results/sensitivity/reference_designs/Morris_*` |
| Sobol (S1, ST) | Same reference knees | N = 256 base samples, scrambled Sobol sequence, first-order and total indices, 500 bootstrap resamples (SALib 1.5.2) | `Sobol_*` |
| Monte Carlo | Every final knee: production, conservative and new final knees, 14 designs | 512 Latin-hypercube samples each (scipy.stats.qmc) | `results/uncertainty/` |

**Monte Carlo statistics:**
- f95 = Status PASS.
- f50 = no violation other than carbon, and a_C,max ≤ 0.50.
- `P_fixed_reference_PASS` is the fraction of samples in which the fixed reference plant itself passes the carbon screen. It is
  reported separately from capture-plant feasibility.
- Percentiles are given over all finite samples ("all") and over samples feasible at the design's own limit ("feasible_own_limit").

The original-convention and corrected (I1, USD membrane cost) versions are both stored. The samples are identical: only the
economics are recomputed.

## 5. Result categories (do not conflate)

1. **Original campaign outputs.** The optimisation as executed, under ORIGINAL economics.
2. **Archive-derived final fronts.** Re-selection and re-costing of archived evaluations; not new optimisation.
3. **Reference-design Morris and Sobol analyses.**
4. **Final-knee Monte Carlo.**
5. **Fixed-design sensitivity.** Scenarios, sweeps and pressure-loss allowances.
6. **Conservative carbon-margin campaign.**
7. **Incomplete-reforming diagnostics.**
