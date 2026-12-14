# Independent benchmark and validation development plan

**Status: proposed next research stage; no benchmark is certified or newly fitted by this release.**

The purpose is to replace dependence on model-development references with independent measured evidence, or independently reproduce a published model when matched measurements are unavailable. These two evidence levels must never be conflated.

| Stage | Task | Acceptance evidence |
|---|---|---|
| B0 | Freeze and reproduce historical V1.0.8 | Source/input hashes, archived checks, new SMOKE then FULL run if required |
| B1 | Search for measured polarization, reforming and OTM flux | Primary sources, cell/material IDs, conditions, data access and rights |
| B2 | Rank benchmark candidates | Match gas composition, temperature, pressure, current density, cell design and measured target |
| B3 | Prepare measured datasets | Immutable raw data, extraction method, uncertainty, units and provenance; split by cell/campaign |
| B4 | Evaluate unchanged V1.0.8 | Predicted vs observed curves; error by fuel/condition; report extrapolation and failures |
| B5 | Reproduce a published comparator model | Exact equations, parameters, published outputs and parity report; distinguish model-to-model verification from experiment |
| B6 | Revise model only if justified | Separate calibration and untouched independent tests; documented changes and uncertainty |
| B7 | Integrate validated components | Thermodynamic balances, pressure/temperature matching and equivalent external-O2 benchmark |
| B8 | Repeat affected optimization | Runtime profiling, independent seeds, convergence histories, Pareto variability and parameter uncertainty |

### Candidate evidence already identified (not yet a matched validation set)

- Höber et al. (2023), DOI 10.1016/j.jpowsour.2023.233449: measured methane reforming and polarization context.
- Troskialina et al. (2023), DOI 10.1016/j.ijhydene.2022.10.020: biogas SOFC experimental study; verify cell/operating conditions.
- Weber (2021), DOI 10.1002/fuce.202100037: methane and propane-derived reformate; distinguish reformate from pure propane and flag current densities outside the original design domain.
- Bittner et al. (2023), DOI 10.1016/j.memsci.2023.121955: original OMR method and reported comparisons; inspect whether any data are genuinely independent of the upstream model development.

Do not use a synthetic dataset to certify experimental accuracy. Do not fit on the same points reported as independent testing. Compare RMSE/MAE, voltage and conversion/flux errors, residual patterns, applicability domain and uncertainty; predefine acceptance tolerances based on measurement and engineering needs. If experimental match is unavailable, explicitly restrict the result to comparative model screening. A reproduced model is useful for implementation cross-checking, not a substitute for experimental validation.

### Computational implementation

Keep `main` and tag `v1.0.8` unchanged. Develop on `benchmark-development` using a separate versioned model, with deterministic tests and failure logs. Optimize only after physical equations and boundaries are approved. Profile expensive kernels before accelerating: Numba JIT for pure numerical kernels after equivalence tests; process-based parallelism for Cantera, CoolProp and OMR using independent state objects, one BLAS thread per worker and an initial target of 20 CPU workers, configurable by hardware. Do not assert runtime improvement before benchmarking. Save all generation-wise statistics and independent Pareto fronts.
