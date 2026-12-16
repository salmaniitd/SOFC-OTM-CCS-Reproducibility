# Fuel-dependent SOFC–OTM–CCS | Computational research archive

Steady-state zero-dimensional system modelling of methane, biogas and propane at a common 100 kW fresh-fuel LHV input, integrating reforming, electrochemistry, oxygen transport membranes, carbon capture and techno-economics.

## Choose the study version

| Version | Purpose | Availability |
|---|---|---|
| [V1.0.8 — historical archive](versions/v1.0.8/) | Original computational study | Original model, inputs, results and audit tools preserved |
| [V1.1.0 — revised study](versions/v1.1.0/) | Revised model and expanded comparative assessment | Partial archive: selected summary datasets; executable model and raw records pending |

The versions are not interchangeable. V1.1.0 changes the electrochemical representation, heat integration and reference-plant economics. Numerical differences are not controlled improvements attributable to a single change.

## Selected results

| Version / OTM knee | Methane | Biogas | Propane |
|---|---:|---:|---:|
| V1.0.8 screening feasible / 300 | 201 | 261 | 199 |
| V1.1.0 screening feasible / 300 | 160 | 143 | 128 |
| V1.0.8 net electrical efficiency (%) | 41.10 | 39.09 | 39.97 |
| V1.1.0 net electrical efficiency (%) | 68.87 | 64.50 | 66.35 |

V1.1.0 summary results are transcribed from the revised supplementary material, not independently reproduced here. See [provenance and archive completion status](versions/v1.1.0/PROVENANCE.md). The study is under review; the results support comparative model screening rather than validated commercial plant predictions.

## Reproduce the historical archive

```bash
git clone https://github.com/salmaniitd/SOFC-OTM-CCS-Reproducibility.git
cd SOFC-OTM-CCS-Reproducibility
git checkout v1.0.8-archive
python tools/check_archive.py
```

The frozen historical branch preserves the original checksum manifest, source, data and instructions. Use its README for environment setup and model execution. Do not run the historical model expecting V1.1.0 results.

## Repository organization

- `versions/v1.0.8/`: historical version entry point.
- `versions/v1.1.0/`: revised study entry point, provenance and summary data.
- Original root model, workbook, `results/original/`, `environment/`, `tools/`, `docs/` and `validation/`: preserved historical content.

## Citation and reuse

Cite the study authors and exact repository commit or version. Public availability does not itself grant a reuse license. Third-party code and experimental data remain subject to their respective terms. The pinned upstream OMR dependency is documented in the historical archive.

