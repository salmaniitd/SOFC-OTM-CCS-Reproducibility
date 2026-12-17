# Fuel-dependent SOFC–OTM–CCS | Computational research archive

Steady-state zero-dimensional system modelling of methane, biogas and propane at a common 100 kW fresh-fuel LHV input, integrating reforming, electrochemistry, oxygen transport membranes, carbon capture and techno-economics.

## Choose the study version

| Version | Purpose | Availability |
|---|---|---|
| [V1.0.8 — historical archive](versions/v1.0.8/) | Original computational study | Original model, inputs, results and audit tools preserved |
| [V1.1.0 — revised study](versions/v1.1.0/) | Revised model and expanded comparative assessment | Frozen Rev A model and inputs, reference plants, selected publication tables and summary data |

The versions are not interchangeable. V1.1.0 changes the electrochemical representation, heat integration and reference-plant economics. Numerical differences are not controlled improvements attributable to a single change.

The revised model is archived with the original frozen manifest. The full raw evaluation archive and uncertainty-analysis workflow are not yet distributed here. The study is under review; model results support comparative screening rather than validated commercial plant predictions.

## Selected results

| Version / OTM knee | Methane | Biogas | Propane |
|---|---:|---:|---:|
| V1.0.8 screening feasible / 300 | 201 | 261 | 199 |
| V1.1.0 screening feasible / 300 | 160 | 143 | 128 |
| V1.0.8 net electrical efficiency (%) | 41.10 | 39.09 | 39.97 |
| V1.1.0 net electrical efficiency (%) | 68.87 | 64.50 | 66.35 |

See [V1.1.0 archive provenance](versions/v1.1.0/PROVENANCE.md) for the distinction between original archived outputs and supplementary transcriptions.

## Reproduce the historical archive

```bash
git clone https://github.com/salmaniitd/SOFC-OTM-CCS-Reproducibility.git
cd SOFC-OTM-CCS-Reproducibility
git checkout v1.0.8-archive
python tools/check_archive.py
```

The frozen historical branch preserves the original checksum manifest, source, data and instructions. Use its README for environment setup and model execution. Do not run the historical model expecting V1.1.0 results.

## Revised study

See [V1.1.0 instructions](versions/v1.1.0/) for the frozen source, pinned dependency, model integrity check and screening/optimization commands. New scenarios will be maintained separately from the frozen nominal campaign.

## Citation and reuse

Cite the study authors and exact repository commit or version. Public availability does not itself grant a reuse license. Third-party code and experimental data remain subject to their respective terms. The pinned upstream OMR source and its original license are included with attribution.
