# S12 NSGA-II budget decision (pilot convergence study, 2026-12-15)

Pilots: NSGA-II (pymoo 0.6.2), population 48, 100 generations (4 800 evaluations), seed 11, all three fuels, both
architectures (EXT = C1R external O₂, 9 variables; OTM = C4, 12 variables), V1.1.0 Gate-3 driver (legacy CCA reference).
Source: `convergence_legacy_pilots.csv`, `convergence_curves_legacy_pilots.csv` (generation histories are unaffected by
the archive-writer issue described in `07_IMPROVED_MASTER_MODEL/GATE3_AMENDMENTS_A_B.md`).

| Run | gen to 99 % of final HV | gen to 99.5 % | gen to 99.9 % | HV change over last 20 gen |
|---|---|---|---|---|
| EXT Methane | 41 | 54 | 74 | 0.03 % |
| EXT Biogas | 27 | 34 | 81 | 0.15 % |
| EXT Propane | 36 | 45 | 77 | 0.05 % |
| OTM Methane | 48 | 65 | 75 | 0.07 % |
| OTM Biogas | 68 | 74 | 99 | 0.38 % |
| OTM Propane | 74 | 84 | 100 | 0.55 % |

Decision
- Production budget **population 48 × 120 generations (5 760 evaluations) for both architectures**, identical for EXT and
  OTM so that the S13 comparison is equivalently optimised (same algorithm, operators, population, generations, seeds).
  The OTM pilots still gained 0.4–0.55 % HV over their last 20 of 100 generations; 120 generations add a 20 % margin.
- Seeds: 11, 23, 37, 41, 53 (five seeds per fuel and architecture).
- Acceptance (checked post hoc on every production run): HV change over the last 20 generations ≤ 0.5 % and the
  seed-to-seed spread of the final HV reported. Runs failing the criterion are reported as not converged (not hidden).
- Objective 2 in production is the CCA against the fixed minimum-LCOE no-capture reference (driver revision A);
  convergence of the pilots refers to the legacy objective and is used only to size the budget.
- Hardware: Kaggle CPU (4 vCPU Xeon 2.2 GHz / EPYC 7B12, 5 concurrent sessions), local Dell Latitude 3410
  (i7-10510U, 4 cores). Pilot wall time per run: EXT 0.23–0.29 h locally; OTM 2.35–2.61 h on Kaggle.
