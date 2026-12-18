# Frozen model V1.1.0

`SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0`, driver revision A with amendments A and B. These files must not be edited.
`FROZEN_MANIFEST_V1_1_0_revA.sha256` lists the 13 protected files, and `python scripts/reproduce.py check` verifies them.

| Path | Content |
|---|---|
| `sofc_v110/` | Plant model: `plant.py` (flowsheet, `simulate()`), `echem.py` and `echem_core.py` (electrochemistry), `thermo.py` (Cantera equilibrium, carbon activity), `omr.py` (interface to the OMR), `pinch.py` (heat integration), `econ.py` (economics), `production_cell_params.json` (calibrated cell parameters) |
| `run_campaign.py` | Driver: 900-case screen (`screen`), NSGA-II optimisation (`nsga`), reference plants (`ref`), fixed design points (`points`) |
| `s14_uq.py` | Morris, Sobol and Monte Carlo driver (`prepare`, `physics`, `assemble`) |
| `reference_plants.json` | Fixed no-capture reference plants (C0, minimum LCOE) used for every CCA |
| `reference_plants_aC050.json` | Constraint-consistent references under a_C ≤ 0.50 (reported separately) |
| `v108/` | V8 input workbook and the V1.0.8 loader that reads it (frozen dependency) |
| `omr_pinned/` | Unmodified upstream OMR code (Bittner et al., Apache-2.0, commit `bfab7f2`) |
| `extensions/air_sens_plant.py` | C2_AIR_SENS compressed-air OTM-feed case. It is generated from the frozen `simulate()` by fixed text substitutions (listed in `AIR_SENS_DRIVER_DIFF.txt`); the frozen files are unchanged. It reproduces the frozen model exactly on the 15 non-AIR_SENS baseline cases. |
| `requirements_kaggle.txt` | Packages installed on the Kaggle CPU kernels used for the OTM runs |

**Minimal use**, from the repository root:

```python
import sys; sys.path.insert(0, "model")
import run_campaign as RC
data, PL, EC = RC.ctx()
r = PL.simulate(data, PL.Inputs(fuel="Methane", config="C4", T_SOFC_C=750.39, ...))
e = EC.economics(data, r, {"Installed_cost_multiplier": 1.0})      # final I1 convention
```

`scripts/reproduce.py` contains the exact calls used for the published designs. See the functions `simulate`, `econ_i1` and
`cmd_baseline`.
