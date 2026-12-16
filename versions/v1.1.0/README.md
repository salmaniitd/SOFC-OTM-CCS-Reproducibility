# V1.1.0 — revised computational study

**Archive status: partial; summary data available.** This directory contains selected numerical tables transcribed from the revised supplementary material. It does not yet contain the complete executable production model, raw screening and optimization archives, or a verified environment. It is not a full reproducibility release.

## Scope
Steady-state 0D SOFC–OTM–CCS comparison at 100 kW fresh-fuel LHV input for methane, 60/40 molar methane/carbon-dioxide biogas, and propane. The revision uses experimentally calibrated electrochemistry, temperature-dependent LSF conductivity through the upstream OMR formulation, temperature-constrained heat recovery (20 K minimum approach), carbon activity checks at the pre-reformer outlet and anode inlet, and equivalent shared design freedoms for membrane and external oxygen architectures.

## Available data
- [Screening summary](data/screening_summary.csv): 900 retained cases; aggregate outcomes and overlapping failure counts.
- [Capture knee summary](data/capture_knees.csv): six selected capture solutions, rounded values.
- [Carbon balance](data/otm_carbon_balance.csv): three OTM knees.
- [Convergence summary](data/convergence.csv): 30 runs; common hypervolume normalization.
- [Conservative carbon scenario](data/carbon_margin.csv): primary five-seed versus single-seed conservative comparison.
- [Data provenance and completion checklist](PROVENANCE.md).

These tables are transcriptions of reported results, not raw simulation records or new simulations. Rounding applies. For the historical model see [V1.0.8](../v1.0.8/).

## Reproducibility status
No V1.1.0 execution command is provided until the actual production code and environment have been archived and tested. The historical V1.0.8 commands must not be used to reproduce V1.1.0.
