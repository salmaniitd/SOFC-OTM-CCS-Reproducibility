# V1.0.8: historical computational archive

The original model (`SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8.py`), input workbook, numerical results, environment record and audit tools
of the first submission. They were moved here unchanged from the repository root. The same files are at tag `v1.0.8` and on branch
`v1.0.8-archive`.

**These are not the results of the revised study.** The revised model is V1.1.0 (`model/`), and its results are in `results/`.
Specifically:
- the V1.0.8 checks are model-development checks, not independent experimental validation;
- the original thermal model uses lumped heat recovery.

The 900 screening case IDs and inputs of V1.0.8 were re-run with V1.1.0. The comparison is in
`results/screening/S11_case_comparison.csv`; the baseline comparison is in `results/baseline/baseline_18case_V108_vs_V110.csv`.

## Integrity check

```bash
cd legacy/v1.0.8
python tools/check_archive.py          # SHA-256 of every archived file (SHA256SUMS.txt)
```

`SHA256SUMS.txt` keeps the original hashes of all archived V1.0.8 files. Four repository-infrastructure entries that no longer
exist were removed: `.gitattributes`, the old CI workflow, `.gitignore` and the old root `README.md`. Those files remain available at
tag `v1.0.8`.

## Historical environment

The archived V1.0.8 run used Windows and Python 3.10.21 (`environment/`). To rebuild it, run the commands in
`environment/README.md` from this folder (`legacy/v1.0.8`).
