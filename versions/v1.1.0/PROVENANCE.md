# Provenance and archive status

## Frozen production source

The original source files, frozen workbook, V1.0.8 workbook loader, pinned OMR and original Rev A SHA-256 manifest are from SOFC_FUEL_FINAL_COMPUTATIONAL_REVIEW.zip, specifically 06_MASTER_SCRIPT_AND_CODE/07_IMPROVED_MASTER_MODEL. The source manifest was checked against the archived bytes before publication. Fixed reference plants originate from 07_INPUT_WORKBOOK_AND_CONFIGURATION/07_IMPROVED_MASTER_MODEL/reference_plants.json; package requirements originate from 07_INPUT_WORKBOOK_AND_CONFIGURATION/kaggle/dataset_code/requirements_kaggle.txt.

OMR source is identical to KabitGit/Ideal-Equilibrium-Oxygen-Membrane-Reactor at commit bfab7f264b9a768532c30353ec63c30a7eba85ed; the original upstream license is included.

## Numerical records

Files in publication_tables/ are byte-identical originals from 19_TABLES_AND_FIGURES/16_PUBLICATION_TABLES in the computational review archive. They retain original column definitions, precision, limitations and archival source paths. Files in data/ are earlier transcriptions from Fuel_Supplementary_V51.docx, Tables S7, S13, S17, S24 and S27; rounding applies.

These are nominal archived results, not newly simulated results. The economic assumptions remain those of the frozen campaign. Later sensitivity investigations must be separately identified.

## Remaining archive items

- Full raw screening and per-run optimization records, full Morris/Sobol/Monte Carlo workflow and outputs, remaining post-processing scripts and complete publication tables.
- Experimental comparison inputs where redistribution is permitted, plus source citations.
- Independent clean-environment numerical reproduction and final manuscript consistency review.

No full reproducibility or integrated experimental validation claim is made at this stage. No reviewer correspondence, private credentials or publisher PDFs are included.
