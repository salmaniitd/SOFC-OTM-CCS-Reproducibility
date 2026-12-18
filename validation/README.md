# Validation and benchmark evidence

Model assessments against measured and published data. The assessment class of every comparison is stated in
`experimental_evidence_register.csv`:
- calibration (in-sample);
- same-cell predictive (out-of-sample);
- frozen cross-cell;
- conditional cell-specific;
- equilibrium-assumption test;
- implementation reproduction;
- evidence gap.

Unfavourable results are kept. Calibration fits are never reported as validation.

| Folder | Content |
|---|---|
| `sofc_same_cell/` | Calibration on Del Zotto et al. 2021 (cell A01), leave-one-temperature-out and composition hold-outs, no-refit benchmarks of the KIT and V1.0.8 formulations, paired composition tests |
| `sofc_cross_cell/` | Frozen-model predictions for independent cells: Höber et al. 2023 (digitised Fig. 3), Tamburrano et al. 2023 and one Weber 2021 operating point |
| `reforming/` | Equilibrium-assumption tests: Tamburrano outlet GC compositions; error metrics against the AGH methane steam-reforming deposit (raw rows not redistributed) |
| `benchmark_reproduction/` | Reproduction of the KIT model's published Table 13 voltages, of the upstream OMR example curves, and of the carbon boundary against a Gibbs minimisation |
| `consolidated_metrics.csv` | All metrics in one table |

The AGH comparison, including the restricted subset reported in the supplementary material (T ≥ 650 °C, 5.03 g Ni, n = 20,
MAE 12.61 percentage points), is recomputed with

```bash
python scripts/reproduce.py reforming --agh-file <path>/ExperimentalData.tab
```

The data file is available from the AGH deposit, doi:10.58032/AGH/MVAWHO. Licences and attribution are listed in
`documentation/DATA_PROVENANCE.md`.
