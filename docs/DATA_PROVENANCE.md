# Data provenance and evidentiary status

The historical V8 workbook is preserved byte-for-byte, including its source register, governance definitions, model-development inputs and assumptions. It is the actual input contract for the archived September 2026 FULL run, rather than the later unified 0D/1D databook. See workbook sheets `00_README`, `12_Source_Register`, `31_OTM_Source_Register`, `34_OTM_Experimental_Flux_DB`, `40_Data_Status_Legend` and `49_Assumption_Register`. Literature-derived entries retain their original evidence labels; their original publications and reuse terms require verification before broader reuse.

- Polarization: 672 model-development points (504 training, 168 held-out), not independent experimental measurements.
- Reforming: methane 91, biogas 195, propane 91 internal benchmark rows; not independent outlet-composition measurements.
- Carbon activity: 441 internal classification cases; equilibrium screening does not establish absence of kinetic or spatial coking.
- OTM: historical literature and interface-check entries; three standalone solver checks demonstrate numerical consistency, not a fully matched independent flux validation.
- The archived soft QA checks did not all pass: the executed reforming MAPE threshold was 10%, not 15%; methane and propane missed it. The polarization R² criterion was 0.985; recorded held-out R² was 0.9817. Review `Validation_Summary.csv` for the complete gate record.

The archive is not an independent validation dataset. The public results workbook differs from its archived original only in two machine-local path cells, with original and public hashes in `results/original/provenance.json`. Numerical results are unchanged. Additional CSVs exported from its original worksheets are convenience views. No unpublished manuscript, peer-review correspondence, purchased articles, credentials, unrelated 1D files or full literature PDF archive are included.

Third-party data attribution and reuse rights must be verified before public redistribution of literature-derived spreadsheet entries. No blanket open-source or open-data license is assigned to the authors' code/data here; the authors should establish the appropriate license and approve public release. The upstream OMR repository identifies its license separately (Apache-2.0).
