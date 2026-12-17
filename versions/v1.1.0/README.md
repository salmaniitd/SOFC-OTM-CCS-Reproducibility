# V1.1.0 — revised computational study

The frozen Rev A production model and inputs are archived in [model/](model/). Selected original publication tables and previously transcribed summary tables are available. This is not yet a complete reproducibility release: the full raw records, uncertainty-analysis workflow and independent clean-environment execution check remain outstanding.

## Scope

Steady-state 0D system comparison at 100 kW fresh-fuel LHV input: methane, 60/40 molar methane/carbon-dioxide biogas and propane. The model combines calibrated electrochemistry, equilibrium reforming and carbon-activity checks, pinned upstream OMR, temperature-constrained heat recovery and techno-economics.

## Archived model

- [Campaign driver](model/run_campaign.py)
- [Physical and economic model package](model/sofc_v110/)
- [Frozen SHA-256 manifest](model/FROZEN_MANIFEST_V1_1_0_revA.sha256)
- [Production calibration parameters](model/sofc_v110/production_cell_params.json)
- [Fixed reference plants](model/reference_plants.json)
- [Kaggle requirements](model/requirements_kaggle.txt)
- [Pinned upstream OMR and license](model/omr_pinned/)
- [Frozen V8 workbook and historical loader](model/v108/)

## Reproduction

The following are commands derived from the archived driver and environment specification, not a claim of a new successful execution. The production optimization used population 48, 120 generations and seeds 11, 23, 37, 41, 53. The archived fixed reference plants must be used for the nominal CCA objective.

```bash
cd versions/v1.1.0/model
sha256sum -c FROZEN_MANIFEST_V1_1_0_revA.sha256
python -m pip install -r requirements_kaggle.txt
python run_campaign.py --help
python run_campaign.py screen --out smoke_output --workers 1 --limit 3
python run_campaign.py screen --out screening_output --workers 4
python run_campaign.py nsga --fuel Methane --arch OTM --seed 11 --pop 48 --gen 120 --workers 4 --out production_output
```

Repeat the final command for Methane, Biogas and Propane, OTM and EXT, and all five seeds to reproduce the nominal campaign. These are CPU computations; the established Kaggle environment is appropriate. Resume only from trusted checkpoints produced by the same configuration. No checkpoint pickle files are distributed.

## Results

- [Original publication tables](publication_tables/): benchmark reproduction, screening, OTM–EXT comparison, seed variability, polishing and economic scenario ranking.
- [Summary data](data/): previously published supplementary transcriptions.
- [Provenance and archive status](PROVENANCE.md).

The original V1.0.8 archive is preserved separately. No subsequent sensitivity scenario overwrites nominal V1.1.0 outputs.
