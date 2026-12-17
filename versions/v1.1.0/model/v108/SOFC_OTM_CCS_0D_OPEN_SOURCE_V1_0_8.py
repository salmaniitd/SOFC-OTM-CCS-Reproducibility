#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8.py
===================================

Fresh, single-file, open-source 0D research workflow for a multi-fuel
SOFC–OTM–CO2-capture study.

Primary study contract
----------------------
Input workbook:
    SOFC_External_Data_Robust_V8_0D_READY.xlsx

Core fuels:
    Methane, Biogas, Propane

Configurations:
    C0  Air-fired afterburner reference
    C1  External pure-O2 oxy-fuel benchmark + CO2 capture
    C2  OTM-integrated oxy-fuel system
    C3  C2 + anode off-gas / CO2 recycle
    C4  Optimization-ready OTM-integrated system
    C2_AIR_SENS  compressed-air OTM feed sensitivity

Open-source physics/software used directly
------------------------------------------
* Cantera   : thermochemistry, equilibrium, species and enthalpy
* OMR_model : unmodified upstream Simulate_OMR oxygen membrane reactor
* SciPy     : calibration and OTM membrane-area root solving
* CoolProp  : real-fluid air/CO2 compressor calculations
* TESPy     : independent air-compressor BOP cross-check
* pymoo     : NSGA-II multi-objective optimization
* SALib     : Morris and Sobol global sensitivity analysis
* NumPy/Pandas/Matplotlib/OpenPyXL : numerics, I/O, figures, result package

Scientific governance
---------------------
1. No local/homemade OTM constitutive equation exists in this script.
   Production OTM physics is ONLY called through:
       from OMR_model import Simulate_OMR
2. The workbook's synthetic/model-development SOFC/reforming/coking blocks are
   treated only as INTERNAL QA evidence, never relabelled as experiments.
3. OTM literature cases retain their workbook evidence class.
4. All three fuels use one equal-LHV basis and one common SOFC model.
5. Optimization starts only after the component/integrated model is executable.
6. This script completes the 0D study. 1D axial segmentation remains a future
   extension, consistent with the V8 workbook study basis.

Run modes
---------
SMOKE : small but end-to-end run. Exercises validation, C0-C4, design sweep,
        NSGA-II and UQ/SALib pipelines.
PILOT : moderate run for trend/feasibility review.
FULL  : comprehensive multi-seed NSGA-II + larger Monte Carlo/Morris/Sobol.

Spyder usage
------------
Open in Spyder connected to the ``sofc_ccs`` environment and run normally.
Default mode is SMOKE. To change it, edit DEFAULT_RUN_MODE below, or use:

    %runfile path/SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_5.py --mode PILOT --wdir

Command line usage
------------------
    python SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_5.py --mode SMOKE
    python SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_5.py --mode PILOT --excel path.xlsx
    python SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_5.py --mode FULL --excel path.xlsx

The FULL run can take many hours because every C2-C4 production evaluation
calls the upstream nonlinear OMR model and its area root solver.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import importlib
import importlib.metadata
import json
import logging
import math
import os
import re
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import traceback
import warnings
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

# -----------------------------------------------------------------------------
# USER-EDITABLE TOP-LEVEL SETTINGS
# -----------------------------------------------------------------------------

SCRIPT_VERSION = "SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8"
DEFAULT_RUN_MODE = "FULL"       # SMOKE | PILOT | FULL; keep SMOKE until validated
DEFAULT_EXCEL_NAME = "SOFC_External_Data_Robust_V8_0D_READY.xlsx"
RANDOM_SEED = 20260828
BIOGAS_FOSSIL_CARBON_FRACTION = 0.0
STRICT_IMPORTS = True
AUTO_INSTALL_MISSING_SUPPORT_PACKAGES = False
# Conservative pure-Python support dependency pin. The production physics packages
# (Cantera/OMR/CoolProp/TESPy) are never auto-reinstalled or upgraded.
AUTO_INSTALL_PACKAGE_SPECS = {}
STRICT_OMR_STANDALONE_GATE = True
CONTINUE_ON_BASELINE_INFEASIBILITY = True
SAVE_TIFF_600DPI = True
# -----------------------------------------------------------------------------
# COMMON TOTAL SOFC ACTIVE-AREA SENSITIVITY
# -----------------------------------------------------------------------------

COMMON_AREA_SOURCE_FUEL = "Methane"
COMMON_AREA_SOURCE_CONFIG = "C0"
COMMON_AREA_REL_TOL = 1.0e-5

# V1.0.5 is a surgical patch of the VERIFIED V1.0.3 baseline.
# Core SOFC, Cantera reforming/coking and upstream OMR equations are unchanged.
# Patched only: residual-combustible normalization, shared feasibility,
# independent energy accounting, and failure-safe UQ/Sobol handling.

# OMR upstream provenance frozen by the study.
OMR_UPSTREAM_REPOSITORY = "KabitGit/Ideal-Equilibrium-Oxygen-Membrane-Reactor"
OMR_UPSTREAM_COMMIT = "bfab7f264b9a768532c30353ec63c30a7eba85ed"

# A small positive number used consistently for numerical protection.
EPS = 1.0e-20
R_J_MOL_K = 8.31446261815324
F_C_MOL = 96485.33212331002
T_REF_ECHEM_K = 800.0 + 273.15
P_REF_BAR = 1.0


# -----------------------------------------------------------------------------
# LAZY THIRD-PARTY IMPORTS
# -----------------------------------------------------------------------------

np = None
pd = None
ct = None
PropsSI = None
Simulate_OMR = None
least_squares = None
brentq = None


def import_required_stack() -> Dict[str, str]:
    """Import and version-audit the production stack.

    The function audits the already-prepared conda environment only. It does not
    install, upgrade, downgrade, or otherwise mutate dependencies during a run.
    It deliberately avoids a ``global`` statement so Spyder remains namespace-safe.
    """
    import numpy as _np
    import pandas as _pd
    import cantera as _ct
    from scipy.optimize import least_squares as _least_squares, brentq as _brentq
    from CoolProp.CoolProp import PropsSI as _PropsSI
    from OMR_model import Simulate_OMR as _Simulate_OMR

    # All dependencies must be installed in the active conda environment BEFORE
    # the study starts. The research script never changes its own environment.
    import scipy  # noqa: F401
    import matplotlib  # noqa: F401
    import openpyxl  # noqa: F401
    import tespy  # noqa: F401
    import pymoo  # noqa: F401
    try:
        import SALib  # noqa: F401
    except ModuleNotFoundError as exc:
        raise ModuleNotFoundError(
            "SALib is not installed in the active Python environment.\n"
            f"Active interpreter: {sys.executable}\n\n"
            "ROOT FIX (Anaconda Prompt):\n"
            "  conda activate sofc_ccs\n"
            "  conda install -c conda-forge \"salib>=1.5.2,<1.6\" -y\n"
            "  python -c \"import numpy,SALib,importlib.metadata as m; print('NumPy',numpy.__version__); print('SALib',m.version('SALib'))\"\n\n"
            "The research script never installs or patches dependencies at runtime."
        ) from exc

    # NumPy 2 removed aliases such as np.NAN. SALib 1.4.x still calls np.NAN
    # in Morris analysis, so that combination is not a valid research environment.
    try:
        _salib_version = importlib.metadata.version("SALib")
    except Exception:
        _salib_version = str(getattr(SALib, "__version__", "0.0.0"))

    def _version_tuple(v: str):
        parts = []
        for token in str(v).split(".")[:3]:
            m = re.match(r"(\d+)", token)
            parts.append(int(m.group(1)) if m else 0)
        while len(parts) < 3:
            parts.append(0)
        return tuple(parts)

    if _version_tuple(_np.__version__)[0] >= 2 and _version_tuple(_salib_version) < (1, 5, 2):
        raise RuntimeError(
            "INCOMPATIBLE UQ STACK: NumPy >=2 is installed together with SALib <1.5.2. "
            "SALib 1.4.x uses the removed np.NAN alias and Morris analysis will fail.\n\n"
            "Fix the environment in Anaconda Prompt, then restart Spyder:\n"
            "  conda activate sofc_ccs\n"
            "  conda install -c conda-forge \"salib>=1.5.2,<1.6\" -y\n"
            "  python -c \"import numpy,importlib.metadata as m; print('NumPy',numpy.__version__); print('SALib',m.version('SALib'))\""
        )
    import pyomo  # noqa: F401

    # Populate the lazily-declared module globals without using the ``global``
    # statement. This is Spyder-safe and preserves the existing code interface.
    globals().update({
        "np": _np,
        "pd": _pd,
        "ct": _ct,
        "PropsSI": _PropsSI,
        "Simulate_OMR": _Simulate_OMR,
        "least_squares": _least_squares,
        "brentq": _brentq,
    })

    modules = [
        ("python", None),
        ("numpy", "numpy"),
        ("scipy", "scipy"),
        ("pandas", "pandas"),
        ("cantera", "cantera"),
        ("CoolProp", "CoolProp"),
        ("tespy", "tespy"),
        ("pymoo", "pymoo"),
        ("SALib", "SALib"),
        ("pyomo", "pyomo"),
        ("matplotlib", "matplotlib"),
        ("openpyxl", "openpyxl"),
    ]
    versions: Dict[str, str] = {}
    for label, dist in modules:
        if label == "python":
            versions[label] = sys.version.replace("\n", " ")
            continue
        try:
            versions[label] = importlib.metadata.version(dist or label)
        except Exception:
            try:
                mod = importlib.import_module(dist or label)
                versions[label] = str(getattr(mod, "__version__", "unknown"))
            except Exception:
                versions[label] = "unknown"

    import OMR_model
    versions["OMR_model_path"] = str(Path(OMR_model.__file__).resolve())
    versions["OMR_model_sha256"] = sha256_file(Path(OMR_model.__file__))
    versions["OMR_Simulate_OMR_available"] = str(hasattr(OMR_model, "Simulate_OMR"))
    versions["GRI30_species"] = str(OMR_model.sol1.n_species)
    return versions


# -----------------------------------------------------------------------------
# GENERAL UTILITIES
# -----------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def finite(x: Any) -> bool:
    try:
        return bool(np.isfinite(float(x)))
    except Exception:
        return False


def safe_float(x: Any, default: float = float("nan")) -> float:
    try:
        y = float(x)
        return y
    except Exception:
        return default


def clip_exp_arg(x: float) -> float:
    return float(np.clip(x, -700.0, 700.0))


def normalize_moles(moles: Mapping[str, float]) -> Dict[str, float]:
    clean = {str(k): max(0.0, float(v)) for k, v in moles.items() if float(v) > EPS}
    total = sum(clean.values())
    if total <= 0:
        raise ValueError("Cannot normalize an empty/zero stream.")
    return {k: v / total for k, v in clean.items()}


def scale_moles(moles: Mapping[str, float], factor: float) -> Dict[str, float]:
    return {k: max(0.0, float(v) * factor) for k, v in moles.items() if float(v) * factor > EPS}


def add_moles(*streams: Mapping[str, float]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for stream in streams:
        for s, n in stream.items():
            out[s] = out.get(s, 0.0) + float(n)
    return {k: v for k, v in out.items() if v > EPS}


def subtract_species(moles: Mapping[str, float], species: str, amount: float) -> Dict[str, float]:
    out = dict(moles)
    out[species] = max(0.0, out.get(species, 0.0) - max(0.0, amount))
    return {k: v for k, v in out.items() if v > EPS}


def composition_string(moles: Mapping[str, float]) -> str:
    x = normalize_moles(moles)
    return ",".join(f"{k}:{v:.16g}" for k, v in x.items())


def molar_flow_total(moles: Mapping[str, float]) -> float:
    return float(sum(max(0.0, v) for v in moles.values()))


def configure_logging(outdir: Path) -> logging.Logger:
    logger = logging.getLogger(SCRIPT_VERSION)
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    fh = logging.FileHandler(outdir / "run.log", encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    return logger


def locate_excel(explicit: Optional[str]) -> Path:
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    script_dir = Path(__file__).resolve().parent
    candidates += [
        script_dir / DEFAULT_EXCEL_NAME,
        Path.cwd() / DEFAULT_EXCEL_NAME,
        script_dir / "SOFC_External_Data_Robust_V8_0D_READY(1).xlsx",
        Path.cwd() / "SOFC_External_Data_Robust_V8_0D_READY(1).xlsx",
    ]
    for p in candidates:
        if p.exists() and p.is_file():
            return p.resolve()
    raise FileNotFoundError(
        "V8 workbook not found. Put it beside this script or pass --excel <path>.\n"
        f"Expected name: {DEFAULT_EXCEL_NAME}"
    )


def new_results_dir(mode: str, explicit: Optional[str] = None) -> Path:
    if explicit:
        p = Path(explicit).expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        p = Path.cwd() / f"results_{SCRIPT_VERSION}_{mode}_{stamp}"
    p.mkdir(parents=True, exist_ok=True)
    (p / "figures").mkdir(exist_ok=True)
    (p / "tables").mkdir(exist_ok=True)
    return p


# -----------------------------------------------------------------------------
# RUN-MODE DEFINITIONS
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class ModeSettings:
    mode: str
    design_rows: int
    pol_rows: int
    reform_rows_per_fuel: int
    coking_rows: int
    opt_pop: int
    opt_gen: int
    opt_seeds: Tuple[int, ...]
    mc_samples: int
    morris_n: int
    sobol_n: int
    save_every_design: int


MODE_SETTINGS = {
    "SMOKE": ModeSettings(
        "SMOKE", 36, 120, 15, 60,
        opt_pop=10, opt_gen=3, opt_seeds=(11,),
        mc_samples=0, morris_n=4, sobol_n=0,
        save_every_design=12,
    ),
    "PILOT": ModeSettings(
        "PILOT", 240, 360, 50, 180,
        opt_pop=24, opt_gen=12, opt_seeds=(11,),
        mc_samples=0, morris_n=8, sobol_n=0,
        save_every_design=40,
    ),
    "FULL": ModeSettings(
        "FULL", 900, 672, 1000000, 441,
        opt_pop=40, opt_gen=40, opt_seeds=(11, 29, 47),
        mc_samples=0, morris_n=20, sobol_n=0,
        save_every_design=100,
    ),
}


# -----------------------------------------------------------------------------
# DATA CLASSES
# -----------------------------------------------------------------------------

@dataclass
class Stream:
    moles: Dict[str, float]  # mol/s
    T_C: float
    P_bar: float
    name: str = ""

    @property
    def n_mol_s(self) -> float:
        return molar_flow_total(self.moles)

    def normalized(self) -> Dict[str, float]:
        return normalize_moles(self.moles)


@dataclass
class ElectrochemParams:
    ASR_ref: float
    E_ASR: float
    i0_an_ref: float
    E_i0_an: float
    i0_cat_ref: float
    E_i0_cat: float
    j_lim: float


@dataclass
class SystemInputs:
    fuel: str
    configuration: str
    Q_LHV_kW: float
    T_SOFC_C: float
    P_sys_bar: float
    S_C: float
    U_f: float
    j_A_cm2: float
    U_O2_cath: float
    f_preref: float
    r_AOGR: float
    r_CO2: float
    T_OTM_C: float
    P_OTM_feed_bar: float
    P_OTM_sweep_bar: float
    OTM_feed_mode: str
    lambda_excess: float
    eps_HR: float
    T_cond_C: float
    P_CO2_final_bar: float
    eta_is: float
    eta_inv: float
    biogas_ch4_fraction: float
    sigma_S_m: float
    membrane_thickness_um: float
    Lc_um: float
    O2_recovery_target: float = 0.75
    vacuum_efficiency: float = 0.65


@dataclass
class WorkbookData:
    path: Path
    sheets: Dict[str, Any]
    model_inputs: Dict[str, Dict[str, Any]]
    cell: Dict[str, Dict[str, Any]]
    fuel_props: Dict[str, Dict[str, Any]]
    econ: Dict[str, Dict[str, Any]]
    otm_econ: Dict[str, Dict[str, Any]]
    uncertainty: Dict[str, Dict[str, Any]]
    otm_uncertainty: Dict[str, Dict[str, Any]]

    def model_value(self, input_id: str, column: str = "Base", default: Any = None) -> Any:
        row = self.model_inputs.get(input_id, {})
        val = row.get(column, default)
        return default if (pd.isna(val) if val is not None else True) else val

    def cell_value(self, parameter: str, column: str = "Base", default: Any = None) -> Any:
        row = self.cell.get(parameter, {})
        val = row.get(column, default)
        return default if (pd.isna(val) if val is not None else True) else val

    def econ_value(self, parameter: str, column: str = "Base", default: float = 0.0) -> float:
        row = self.econ.get(parameter, {})
        val = row.get(column, default)
        return safe_float(val, default)

    def otm_econ_value(self, parameter: str, column: str = "Base", default: float = 0.0) -> float:
        row = self.otm_econ.get(parameter, {})
        val = row.get(column, default)
        return safe_float(val, default)


# -----------------------------------------------------------------------------
# WORKBOOK READER / CONTRACT AUDIT
# -----------------------------------------------------------------------------

REQUIRED_SHEETS = [
    "02_Polarization_Data", "03_Methane_Reforming", "04_Biogas_Reforming",
    "05_Propane_Reforming", "06_Coking_Data", "09_Economic_Data",
    "10_Uncertainty_Ranges", "11_Simulation_Design", "13_Cell_Definition",
    "16_Fuel_Properties", "17_Optimization_Bounds", "18_Run_Mode_Index",
    "23_OTM_Materials", "24_OTM_Validation_Cases", "29_OTM_Uncertainty",
    "30_OTM_Economic_Data", "35_OMR_Direct_Production",
    "37_OMR_Runtime_Interface", "39_0D_Study_Basis", "42_0D_Model_Inputs",
    "43_Config_C0_C4", "45_KPI_Definitions", "46_Validation_Master",
    "47_0D_Baseline_Cases", "48_OpenSource_Stack", "49_Assumption_Register",
]


TABLE_KEY_COLUMNS: Dict[str, Sequence[str]] = {
    "02_Polarization_Data": ("Dataset_ID", "Temperature_C", "Cell_Voltage_V"),
    "03_Methane_Reforming": ("Dataset_ID", "Temperature_C", "S_C"),
    "04_Biogas_Reforming": ("Dataset_ID", "Temperature_C", "S_C"),
    "05_Propane_Reforming": ("Dataset_ID", "Temperature_C", "S_C"),
    "06_Coking_Data": ("Dataset_ID", "Fuel", "Carbon_Detected"),
    "09_Economic_Data": ("Parameter",),
    "10_Uncertainty_Ranges": ("Parameter",),
    "11_Simulation_Design": ("Case_ID", "Fuel"),
    "13_Cell_Definition": ("Parameter",),
    "16_Fuel_Properties": ("Fuel", "LHV_MJ_kg"),
    "17_Optimization_Bounds": ("Variable", "Symbol", "Low", "High"),
    "18_Run_Mode_Index": ("Run_Mode",),
    "23_OTM_Materials": ("Material_ID",),
    "24_OTM_Validation_Cases": ("Case_ID", "Material_ID"),
    "29_OTM_Uncertainty": ("Parameter",),
    "30_OTM_Economic_Data": ("Parameter",),
    "35_OMR_Direct_Production": (),
    "37_OMR_Runtime_Interface": (),
    "39_0D_Study_Basis": (),
    "42_0D_Model_Inputs": ("Input_ID", "Parameter"),
    "43_Config_C0_C4": ("Feature",),
    "45_KPI_Definitions": ("KPI_ID", "Metric"),
    "46_Validation_Master": ("Gate_ID", "Subsystem"),
    "47_0D_Baseline_Cases": ("Case_ID", "Fuel", "Configuration"),
    "48_OpenSource_Stack": (),
    "49_Assumption_Register": (),
}


def _detect_header_row(path: Path, sheet: str, preview_rows: int = 10) -> int:
    """Detect the true tabular header row instead of assuming one Excel row.

    V8 intentionally contains legacy and new sheets. Some have headers on Excel
    row 3 and others on row 4. A universal ``header=3`` therefore corrupts the
    fuel-property and optimization tables. We score the first rows by explicit
    contract keys first, then by non-empty field count.
    """
    raw = pd.read_excel(path, sheet_name=sheet, header=None, nrows=preview_rows, engine="openpyxl")
    anchors = set(TABLE_KEY_COLUMNS.get(sheet, ()))
    best_row = None
    best_score = -1
    for idx, row in raw.iterrows():
        vals = [str(v).strip() for v in row.tolist() if not pd.isna(v)]
        vset = set(vals)
        anchor_hits = sum(1 for a in anchors if a in vset)
        # Contract-key hits dominate; field count breaks ties and also handles
        # metadata-only sheets where no key columns are consumed by the script.
        score = anchor_hits * 1000 + len(vals)
        if score > best_score:
            best_score = score
            best_row = int(idx)
    if best_row is None:
        raise RuntimeError(f"Could not detect a header row in sheet {sheet!r}.")
    return best_row


def read_table(path: Path, sheet: str) -> Any:
    header_row = _detect_header_row(path, sheet)
    df = pd.read_excel(path, sheet_name=sheet, header=header_row, engine="openpyxl")
    # Normalize accidental whitespace while preserving exact scientific symbols.
    df.columns = [str(c).strip() if not pd.isna(c) else c for c in df.columns]
    df = df.dropna(how="all").reset_index(drop=True)
    required = tuple(TABLE_KEY_COLUMNS.get(sheet, ()))
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise RuntimeError(
            f"Workbook table contract failed for {sheet}: missing columns {missing}. "
            f"Detected Excel header row {header_row + 1}; columns={list(df.columns)}"
        )
    return df


def records_by(df: Any, key: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    if key not in df.columns:
        return out
    for _, row in df.iterrows():
        k = row.get(key)
        if pd.isna(k):
            continue
        out[str(k).strip()] = row.to_dict()
    return out


def load_workbook_contract(path: Path, logger: logging.Logger) -> WorkbookData:
    xls = pd.ExcelFile(path, engine="openpyxl")
    missing = [s for s in REQUIRED_SHEETS if s not in xls.sheet_names]
    if missing:
        raise RuntimeError(f"V8 workbook contract missing required sheets: {missing}")

    sheets: Dict[str, Any] = {}
    for s in REQUIRED_SHEETS:
        sheets[s] = read_table(path, s)

    model_inputs = records_by(sheets["42_0D_Model_Inputs"], "Input_ID")
    cell = records_by(sheets["13_Cell_Definition"], "Parameter")
    fuel_props = records_by(sheets["16_Fuel_Properties"], "Fuel")
    econ = records_by(sheets["09_Economic_Data"], "Parameter")
    otm_econ = records_by(sheets["30_OTM_Economic_Data"], "Parameter")
    uncertainty = records_by(sheets["10_Uncertainty_Ranges"], "Parameter")
    otm_uncertainty = records_by(sheets["29_OTM_Uncertainty"], "Parameter")

    # Fail at the data-contract boundary, not later inside the physics model.
    missing_fuels = [f for f in ("Methane", "Biogas", "Propane") if f not in fuel_props]
    if missing_fuels:
        raise RuntimeError(
            f"16_Fuel_Properties did not load the required fuel records: {missing_fuels}. "
            f"Loaded keys={list(fuel_props)}"
        )
    opt_cols = set(sheets["17_Optimization_Bounds"].columns)
    for col in ("Variable", "Symbol", "Low", "High"):
        if col not in opt_cols:
            raise RuntimeError(
                f"17_Optimization_Bounds contract missing column {col!r}; "
                f"loaded columns={list(sheets['17_Optimization_Bounds'].columns)}"
            )

    required_inputs = [
        "SYS-001", "FUEL-002", "FUEL-003", "FUEL-004", "FUEL-005",
        "SOFC-001", "SOFC-002", "SOFC-003", "SOFC-004", "SOFC-005",
        "SOFC-006", "SOFC-007", "SOFC-008", "SOFC-009", "SOFC-010",
        "SOFC-011", "OTM-002", "OTM-003", "OTM-004", "OTM-005",
        "OTM-006", "OTM-007", "OTM-009", "AF-001", "HR-001",
        "CCS-001", "CCS-002", "CCS-003",
    ]
    miss_inputs = [x for x in required_inputs if x not in model_inputs]
    if miss_inputs:
        raise RuntimeError(f"42_0D_Model_Inputs missing Input_ID rows: {miss_inputs}")

    logger.info("Workbook contract: PASS | %s", path)
    logger.info("Workbook SHA256: %s", sha256_file(path))
    return WorkbookData(
        path=path, sheets=sheets, model_inputs=model_inputs, cell=cell,
        fuel_props=fuel_props, econ=econ, otm_econ=otm_econ,
        uncertainty=uncertainty, otm_uncertainty=otm_uncertainty,
    )


# -----------------------------------------------------------------------------
# CANTERA SPECIES / STREAM UTILITIES
# -----------------------------------------------------------------------------

_GAS_TEMPLATE = None
_GRAPHITE_TEMPLATE = None
_SPECIES_ATOMS: Dict[Tuple[str, str], float] = {}
_SPECIES_MW: Dict[str, float] = {}


def gas_template():
    obj = globals().get("_GAS_TEMPLATE")
    if obj is None:
        obj = ct.Solution("gri30.yaml")
        globals()["_GAS_TEMPLATE"] = obj
    return obj


def graphite_template():
    obj = globals().get("_GRAPHITE_TEMPLATE")
    if obj is None:
        obj = ct.Solution("graphite.yaml")
        globals()["_GRAPHITE_TEMPLATE"] = obj
    return obj


def species_atoms(species: str, elem: str) -> float:
    key = (species, elem)
    if key not in _SPECIES_ATOMS:
        g = gas_template()
        try:
            _SPECIES_ATOMS[key] = float(g.n_atoms(species, elem))
        except Exception:
            _SPECIES_ATOMS[key] = 0.0
    return _SPECIES_ATOMS[key]


def species_mw_kg_per_mol(species: str) -> float:
    if species not in _SPECIES_MW:
        g = gas_template()
        idx = g.species_index(species)
        _SPECIES_MW[species] = float(g.molecular_weights[idx]) / 1000.0
    return _SPECIES_MW[species]


def element_totals(moles: Mapping[str, float], elements: Sequence[str] = ("C", "H", "O", "N", "Ar")) -> Dict[str, float]:
    return {
        e: sum(float(n) * species_atoms(s, e) for s, n in moles.items())
        for e in elements
    }


def stream_mass_kg_s(stream: Stream) -> float:
    return sum(n * species_mw_kg_per_mol(s) for s, n in stream.moles.items())


def stream_enthalpy_kW(stream: Stream) -> float:
    n = stream.n_mol_s
    if n <= EPS:
        return 0.0
    gas = ct.Solution("gri30.yaml")
    gas.TPX = stream.T_C + 273.15, stream.P_bar * 1e5, composition_string(stream.moles)
    # enthalpy_mole is J/kmol. n is mol/s -> divide by 1000.
    return float(gas.enthalpy_mole * n / 1000.0 / 1000.0)  # kW


def recover_total_moles_from_atoms(x: Mapping[str, float], atom_in: Mapping[str, float]) -> float:
    candidates = []
    for e, total in atom_in.items():
        if total <= EPS:
            continue
        atoms_per_mole = sum(float(xi) * species_atoms(s, e) for s, xi in x.items())
        if atoms_per_mole > EPS:
            candidates.append(total / atoms_per_mole)
    if not candidates:
        raise RuntimeError("Cannot recover equilibrium total molar flow from elemental balances.")
    return float(np.median(candidates))


def equilibrate_stream(stream: Stream, constraint: str = "TP") -> Stream:
    """Equilibrate a gas stream while recovering absolute molar flow by atom balance."""
    atom_in = element_totals(stream.moles)
    gas = ct.Solution("gri30.yaml")
    gas.TPX = stream.T_C + 273.15, stream.P_bar * 1e5, composition_string(stream.moles)
    gas.equilibrate(constraint)
    x = {s: float(gas.X[i]) for i, s in enumerate(gas.species_names) if gas.X[i] > 1e-16}
    n_out = recover_total_moles_from_atoms(x, atom_in)
    moles = {s: xi * n_out for s, xi in x.items() if xi * n_out > EPS}
    return Stream(moles=moles, T_C=float(gas.T - 273.15), P_bar=float(gas.P / 1e5), name=stream.name)


def mix_and_equilibrate(streams: Sequence[Stream], T_C: float, P_bar: float, constraint: str = "TP", name: str = "") -> Stream:
    m = add_moles(*(s.moles for s in streams))
    return equilibrate_stream(Stream(m, T_C, P_bar, name=name), constraint=constraint)


def stoich_o2_demand_mol_s(moles: Mapping[str, float]) -> float:
    """O2 needed to fully oxidize C->CO2 and H->H2O, accounting for species oxygen."""
    demand = 0.0
    for s, n in moles.items():
        c = species_atoms(s, "C")
        h = species_atoms(s, "H")
        o = species_atoms(s, "O")
        nu = c + h / 4.0 - o / 2.0
        if nu > 0:
            demand += float(n) * nu
    return max(0.0, demand)


def fresh_fuel_moles(fuel: str, n_feed_mol_s: float, x_ch4_biogas: float) -> Dict[str, float]:
    f = fuel.strip().lower()
    if f == "methane":
        return {"CH4": n_feed_mol_s}
    if f == "biogas":
        x = float(x_ch4_biogas)
        return {"CH4": n_feed_mol_s * x, "CO2": n_feed_mol_s * (1.0 - x)}
    if f == "propane":
        return {"C3H8": n_feed_mol_s}
    raise ValueError(f"Unsupported core fuel: {fuel}")


def hydrocarbon_carbon_mol_s(fuel: str, n_feed_mol_s: float, x_ch4_biogas: float) -> float:
    f = fuel.lower()
    if f == "methane":
        return n_feed_mol_s
    if f == "biogas":
        return n_feed_mol_s * x_ch4_biogas
    if f == "propane":
        return n_feed_mol_s * 3.0
    raise ValueError(fuel)


def total_fresh_carbon_mol_s(fuel_moles: Mapping[str, float]) -> float:
    return sum(n * species_atoms(s, "C") for s, n in fuel_moles.items())


# -----------------------------------------------------------------------------
# REFORMING / PRE-REFORMING / CARBON RISK
# -----------------------------------------------------------------------------


def fractional_prereform(stream: Stream, fraction: float) -> Tuple[Stream, float]:
    """
    Reduced-order pre-reforming representation.

    A fraction of the incoming stream is brought to TP equilibrium at the SOFC
    inlet temperature; the remainder bypasses that equilibrium block. This makes
    f_preref explicit without introducing an unlisted prereformer temperature.
    The approximation is recorded in results as a scientific modelling choice.
    """
    f = float(np.clip(fraction, 0.0, 1.0))
    if f <= EPS:
        return stream, 0.0
    eq_in = Stream(scale_moles(stream.moles, f), stream.T_C, stream.P_bar, name="prereformer_eq_part")
    bypass = scale_moles(stream.moles, 1.0 - f)
    H_in = stream_enthalpy_kW(eq_in)
    eq_out = equilibrate_stream(eq_in, "TP")
    H_out = stream_enthalpy_kW(eq_out)
    combined = Stream(add_moles(eq_out.moles, bypass), stream.T_C, stream.P_bar, name="anode_inlet_after_prereform")
    return combined, H_out - H_in


def reforming_equilibrium_basis(fuel: str, T_C: float, P_bar: float, S_C: float, x_ch4_bio: float = 0.6) -> Dict[str, float]:
    """Full-equilibrium basis calculation used for internal reforming QA."""
    n_feed = 1.0
    fuel_m = fresh_fuel_moles(fuel, n_feed, x_ch4_bio)
    hc_c = hydrocarbon_carbon_mol_s(fuel, n_feed, x_ch4_bio)
    steam = {"H2O": S_C * hc_c}
    s = Stream(add_moles(fuel_m, steam), T_C, P_bar, name="reforming_QA")
    out = equilibrate_stream(s, "TP")
    dry = {k: v for k, v in out.moles.items() if k != "H2O"}
    nd = sum(dry.values())
    species = ["H2", "CO", "CO2", "CH4", "C3H8", "C2H4"]
    return {sp: 100.0 * dry.get(sp, 0.0) / max(nd, EPS) for sp in species}


def standard_gibbs_RT_at_T(T_K: float) -> Tuple[Any, Any]:
    gas = ct.Solution("gri30.yaml")
    gas.TP = T_K, 1e5
    graphite = ct.Solution("graphite.yaml")
    graphite.TP = T_K, 1e5
    return gas, graphite


def carbon_activity(stream: Stream) -> Dict[str, float]:
    """Carbon activities from methane cracking, Boudouard and CO hydrogenation."""
    # Use a gas-equilibrated diagnostic state at the requested TP.
    eq = equilibrate_stream(stream, "TP")
    x = eq.normalized()
    T_K = eq.T_C + 273.15
    P_bar = eq.P_bar
    gas, graphite = standard_gibbs_RT_at_T(T_K)

    gRT = {s: float(gas.standard_gibbs_RT[gas.species_index(s)]) for s in ["CH4", "H2", "CO", "CO2", "H2O"]}
    gC_RT = float(graphite.standard_gibbs_RT[0])

    p = {s: max(EPS, x.get(s, 0.0) * P_bar / P_REF_BAR) for s in gRT}

    # CH4 -> C + 2H2
    dgrt_crack = gC_RT + 2.0 * gRT["H2"] - gRT["CH4"]
    K_crack = math.exp(clip_exp_arg(-dgrt_crack))
    a_crack = K_crack * p["CH4"] / max(p["H2"] ** 2, EPS)

    # 2CO -> CO2 + C
    dgrt_boud = gRT["CO2"] + gC_RT - 2.0 * gRT["CO"]
    K_boud = math.exp(clip_exp_arg(-dgrt_boud))
    a_boud = K_boud * p["CO"] ** 2 / max(p["CO2"], EPS)

    # CO + H2 -> C + H2O
    dgrt_hyd = gC_RT + gRT["H2O"] - gRT["CO"] - gRT["H2"]
    K_hyd = math.exp(clip_exp_arg(-dgrt_hyd))
    a_hyd = K_hyd * p["CO"] * p["H2"] / max(p["H2O"], EPS)

    vals = {
        "aC_methane_cracking": float(a_crack),
        "aC_boudouard": float(a_boud),
        "aC_CO_hydrogenation": float(a_hyd),
    }
    vals["aC_max"] = float(max(vals.values()))
    vals["carbon_safety_margin"] = 1.0 - vals["aC_max"]
    return vals


def equilibrium_solid_carbon_mol(stream: Stream) -> float:
    """Independent Cantera multiphase carbon-stability diagnostic."""
    gas = ct.Solution("gri30.yaml")
    gas.TPX = stream.T_C + 273.15, stream.P_bar * 1e5, composition_string(stream.moles)
    graphite = ct.Solution("graphite.yaml")
    graphite.TP = stream.T_C + 273.15, stream.P_bar * 1e5
    # Use numeric phase amounts as a conserved basis. Tiny graphite seed enables the phase.
    mix = ct.Mixture([(gas, max(stream.n_mol_s, EPS)), (graphite, 1e-30)])
    mix.T = stream.T_C + 273.15
    mix.P = stream.P_bar * 1e5
    # Explicit Gibbs solver is substantially quieter/more robust than the
    # automatic VCS path for trace graphite seeds in Cantera 3.1. This block is
    # an independent diagnostic only; the primary safety gate is carbon activity.
    try:
        mix.equilibrate(
            "TP", solver="gibbs", rtol=1e-9, max_steps=5000,
            max_iter=500, estimate_equil=-1, log_level=0
        )
    except Exception:
        # Do not allow an auxiliary graphite diagnostic to kill an otherwise
        # valid 0D run. Callers already treat NaN as unavailable diagnostic data.
        return float("nan")
    try:
        carbon = float(mix.phase_moles()[1]) - 1e-30
    except Exception:
        carbon = 0.0
    return max(0.0, carbon)


# -----------------------------------------------------------------------------
# SOFC ELECTROCHEMISTRY
# -----------------------------------------------------------------------------


def standard_reversible_voltage(T_K: float, reaction: str) -> float:
    gas = ct.Solution("gri30.yaml")
    gas.TP = T_K, 1e5
    g = {s: gas.standard_gibbs_RT[gas.species_index(s)] * R_J_MOL_K * T_K for s in ["H2", "H2O", "O2", "CO", "CO2"]}
    if reaction == "H2":
        dg = g["H2O"] - g["H2"] - 0.5 * g["O2"]
    elif reaction == "CO":
        dg = g["CO2"] - g["CO"] - 0.5 * g["O2"]
    else:
        raise ValueError(reaction)
    return float(-dg / (2.0 * F_C_MOL))


def effective_nernst_voltage(T_C: float, P_bar: float, anode_moles: Mapping[str, float], cathode_o2_frac: float) -> float:
    """H2/CO weighted reversible potential using Cantera standard Gibbs energy."""
    # Equilibrate a copy only for electrochemical potential evaluation. This does
    # not replace the explicit fractional prereformer material stream.
    diagnostic = equilibrate_stream(Stream(dict(anode_moles), T_C, P_bar, "nernst_state"), "TP")
    x = diagnostic.normalized()
    T_K = T_C + 273.15
    pO2 = max(EPS, cathode_o2_frac * P_bar / P_REF_BAR)

    potentials = []
    weights = []
    if x.get("H2", 0.0) > 1e-12 and x.get("H2O", 0.0) > 1e-12:
        E0 = standard_reversible_voltage(T_K, "H2")
        q = max(EPS, x["H2"] * P_bar / P_REF_BAR) * math.sqrt(pO2) / max(EPS, x["H2O"] * P_bar / P_REF_BAR)
        E = E0 + R_J_MOL_K * T_K / (2.0 * F_C_MOL) * math.log(q)
        potentials.append(E)
        weights.append(x["H2"])
    if x.get("CO", 0.0) > 1e-12 and x.get("CO2", 0.0) > 1e-12:
        E0 = standard_reversible_voltage(T_K, "CO")
        q = max(EPS, x["CO"] * P_bar / P_REF_BAR) * math.sqrt(pO2) / max(EPS, x["CO2"] * P_bar / P_REF_BAR)
        E = E0 + R_J_MOL_K * T_K / (2.0 * F_C_MOL) * math.log(q)
        potentials.append(E)
        weights.append(x["CO"])
    if not potentials:
        raise RuntimeError("No electrochemically usable H2/H2O or CO/CO2 pair in Nernst state.")
    return float(np.average(potentials, weights=weights))


def electrochem_losses(j: float, T_C: float, p: ElectrochemParams) -> Dict[str, float]:
    T = T_C + 273.15
    ASR = p.ASR_ref * math.exp(clip_exp_arg(p.E_ASR / R_J_MOL_K * (1.0 / T - 1.0 / T_REF_ECHEM_K)))
    i0_an = p.i0_an_ref * math.exp(clip_exp_arg(-p.E_i0_an / R_J_MOL_K * (1.0 / T - 1.0 / T_REF_ECHEM_K)))
    # V8 provides cell-level polarization data, not electrode-resolved EIS data.
    # Therefore use one effective Butler-Volmer/asinh activation term calibrated
    # at cell level. Adding a second fixed cathode activation term double-counted
    # activation loss and caused the negative-R2 calibration observed in V1.0.1.
    # The cathode-specific parameters are retained in the workbook for future
    # electrode-resolved/1D work but are not independently identifiable in this 0D fit.
    i0_cat = p.i0_cat_ref * math.exp(clip_exp_arg(-p.E_i0_cat / R_J_MOL_K * (1.0 / T - 1.0 / T_REF_ECHEM_K)))
    eta_an = R_J_MOL_K * T / F_C_MOL * np.arcsinh(j / max(2.0 * i0_an, EPS))
    eta_cat = 0.0
    eta_ohm = j * ASR
    if j >= p.j_lim:
        eta_conc = float("inf")
    else:
        eta_conc = -R_J_MOL_K * T / (2.0 * F_C_MOL) * math.log(max(EPS, 1.0 - j / p.j_lim))
    return {
        "ASR_ohm_cm2": float(ASR),
        "i0_an_A_cm2": float(i0_an),
        "i0_cat_A_cm2": float(i0_cat),
        "eta_act_an_V": float(eta_an),
        "eta_act_cat_V": float(eta_cat),
        "eta_ohmic_V": float(eta_ohm),
        "eta_conc_V": float(eta_conc),
    }


def cell_voltage(T_C: float, P_bar: float, j: float, anode_moles: Mapping[str, float], cathode_o2_frac: float, p: ElectrochemParams) -> Dict[str, float]:
    E = effective_nernst_voltage(T_C, P_bar, anode_moles, cathode_o2_frac)
    losses = electrochem_losses(j, T_C, p)
    V = E - losses["eta_act_an_V"] - losses["eta_act_cat_V"] - losses["eta_ohmic_V"] - losses["eta_conc_V"]
    return {"E_nernst_V": E, "V_cell_V": float(V), **losses}


def base_electrochem_params(data: WorkbookData) -> ElectrochemParams:
    return ElectrochemParams(
        ASR_ref=float(data.model_value("SOFC-006")),
        E_ASR=float(data.model_value("SOFC-007")),
        i0_an_ref=float(data.model_value("SOFC-008")),
        E_i0_an=float(data.model_value("SOFC-009")),
        i0_cat_ref=float(data.cell_value("i0_cathode_ref_A_cm2", default=0.12)),
        E_i0_cat=float(data.cell_value("i0_cathode_activation_energy_J_mol", default=55000.0)),
        j_lim=float(data.model_value("SOFC-010")),
    )


def polarization_row_prediction(row: Mapping[str, Any], p: ElectrochemParams) -> float:
    """Predict the polarization dataset using its measured/reference OCV.

    The V8 polarization table is explicitly a loss-calibration dataset and contains
    ``OCV_V``. Calibrating ASR/exchange-current parameters against a separately
    recomputed Cantera Nernst voltage mixes reversible-voltage bias with kinetic
    losses and produced the spurious negative R2 seen in V1.0.1. For internal QA,
    OCV is therefore the reversible-voltage anchor and only the polarization losses
    are fitted. The integrated plant model still computes Nernst voltage from
    Cantera using the local anode/cathode state.
    """
    T = float(row["Temperature_C"])
    j = float(row["Current_Density_A_cm2"])
    ocv = safe_float(row.get("OCV_V"), float("nan"))
    if not finite(ocv):
        # Fallback for any future experimental row that lacks OCV.
        P = float(row["Pressure_bar"])
        h2 = max(0.0, float(row.get("Anode_H2_molfrac", 0.0)))
        co = max(0.0, float(row.get("Anode_CO_molfrac", 0.0)))
        h2o = max(0.0, float(row.get("Steam_molfrac", 0.0)))
        rest = max(0.0, 1.0 - h2 - co - h2o)
        anode = {"H2": h2, "CO": co, "H2O": h2o}
        if rest > 0:
            anode["CO2"] = rest
        cath_o2 = max(1e-6, float(row.get("Cathode_O2_Fraction", 0.21)))
        ocv = effective_nernst_voltage(T, P, anode, cath_o2)
    losses = electrochem_losses(j, T, p)
    return float(
        ocv
        - losses["eta_act_an_V"]
        - losses["eta_act_cat_V"]
        - losses["eta_ohmic_V"]
        - losses["eta_conc_V"]
    )


def r2_score_np(y_true: Sequence[float], y_pred: Sequence[float]) -> float:
    y = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    mask = np.isfinite(y) & np.isfinite(yp)
    y, yp = y[mask], yp[mask]
    if len(y) < 2:
        return float("nan")
    ss_res = float(np.sum((y - yp) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2))
    return float(1.0 - ss_res / max(ss_tot, EPS))


def metrics_regression(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    mape_min_abs: float = 1e-8,
) -> Dict[str, float]:
    """Regression metrics with a physically meaningful MAPE floor.

    MAPE is undefined/unstable for trace species approaching zero. The supervisor
    workbook explicitly asks for *major-species* MAPE, so reforming validation can
    provide a threshold in mol%. R2/RMSE/MAE still use all finite observations.
    """
    y = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    mask = np.isfinite(y) & np.isfinite(yp)
    y, yp = y[mask], yp[mask]
    if not len(y):
        return {"R2": float("nan"), "RMSE": float("nan"), "MAE": float("nan"), "MAPE_pct": float("nan"), "MAPE_N": 0, "N": 0}
    mape_mask = np.abs(y) >= float(mape_min_abs)
    if np.any(mape_mask):
        mape = float(100.0 * np.mean(np.abs((y[mape_mask] - yp[mape_mask]) / np.abs(y[mape_mask]))))
        mape_n = int(np.sum(mape_mask))
    else:
        mape = float("nan")
        mape_n = 0
    return {
        "R2": r2_score_np(y, yp),
        "RMSE": float(np.sqrt(np.mean((y - yp) ** 2))),
        "MAE": float(np.mean(np.abs(y - yp))),
        "MAPE_pct": mape,
        "MAPE_N": mape_n,
        "N": int(len(y)),
    }


def calibrate_sofc_internal(data: WorkbookData, mode: ModeSettings, logger: logging.Logger) -> Tuple[ElectrochemParams, Any, Any]:
    df = data.sheets["02_Polarization_Data"].copy()
    df = df.dropna(subset=["Temperature_C", "Pressure_bar", "Current_Density_A_cm2", "Cell_Voltage_V"])
    if len(df) > mode.pol_rows:
        # deterministic balanced thinning over the entire ordered table
        idx = np.linspace(0, len(df) - 1, mode.pol_rows).astype(int)
        df = df.iloc[idx].reset_index(drop=True)
    else:
        df = df.reset_index(drop=True)

    base = base_electrochem_params(data)
    # Deterministic 75/25 split; source is internal MODEL_DEVELOPMENT_REFERENCE.
    train_mask = np.arange(len(df)) % 4 != 0
    train = df.loc[train_mask].copy()
    valid = df.loc[~train_mask].copy()

    x0 = np.array([base.ASR_ref, base.E_ASR, base.i0_an_ref, base.E_i0_an, base.j_lim])
    lb = np.array([
        float(data.cell_value("ASR_ref_ohm_cm2", "Low", 0.09)),
        float(data.cell_value("ASR_activation_energy_J_mol", "Low", 35000)),
        float(data.cell_value("i0_anode_ref_A_cm2", "Low", 0.07)),
        float(data.cell_value("i0_anode_activation_energy_J_mol", "Low", 18000)),
        float(data.cell_value("Limiting_current_A_cm2", "Low", 1.25)),
    ])
    ub = np.array([
        float(data.cell_value("ASR_ref_ohm_cm2", "High", 0.18)),
        float(data.cell_value("ASR_activation_energy_J_mol", "High", 70000)),
        float(data.cell_value("i0_anode_ref_A_cm2", "High", 0.2)),
        float(data.cell_value("i0_anode_activation_energy_J_mol", "High", 45000)),
        float(data.cell_value("Limiting_current_A_cm2", "High", 2.0)),
    ])

    rows = train.to_dict("records")
    y_train = train["Cell_Voltage_V"].astype(float).values

    def unpack(x):
        return ElectrochemParams(
            ASR_ref=x[0], E_ASR=x[1], i0_an_ref=x[2], E_i0_an=x[3],
            i0_cat_ref=base.i0_cat_ref, E_i0_cat=base.E_i0_cat, j_lim=x[4],
        )

    def residuals(x):
        p = unpack(x)
        preds = []
        for r in rows:
            try:
                preds.append(polarization_row_prediction(r, p))
            except Exception:
                preds.append(0.2)
        return np.asarray(preds) - y_train

    logger.info("SOFC internal calibration: %d train / %d held-out rows", len(train), len(valid))
    fit = least_squares(residuals, x0=x0, bounds=(lb, ub), max_nfev=250, loss="soft_l1")
    pfit = unpack(fit.x)

    for subset_name, subset in [("TRAIN", train), ("HOLDOUT", valid)]:
        preds = []
        for r in subset.to_dict("records"):
            try:
                preds.append(polarization_row_prediction(r, pfit))
            except Exception:
                preds.append(float("nan"))
        subset["Predicted_V"] = preds
        subset["Residual_V"] = subset["Predicted_V"] - subset["Cell_Voltage_V"].astype(float)
        m = metrics_regression(subset["Cell_Voltage_V"], subset["Predicted_V"])
        logger.info("SOFC %s QA: R2=%.5f RMSE=%.5f V | internal development evidence", subset_name, m["R2"], m["RMSE"])

    return pfit, train, valid


# -----------------------------------------------------------------------------
# SOFC MATERIAL / ELECTRON BALANCE
# -----------------------------------------------------------------------------


def anode_electrochemical_step(anode_in: Stream, U_f: float) -> Tuple[Stream, float]:
    demand = stoich_o2_demand_mol_s(anode_in.moles)
    n_o2_ion = float(np.clip(U_f, 0.0, 0.999999)) * demand
    oxidized = add_moles(anode_in.moles, {"O2": n_o2_ion})
    out = equilibrate_stream(Stream(oxidized, anode_in.T_C, anode_in.P_bar, "anode_out"), "TP")
    return out, n_o2_ion


def build_anode_with_recycle(
    fresh_base: Stream,
    U_f: float,
    f_preref: float,
    r_AOGR: float,
    max_iter: int = 60,
    tol: float = 1e-7,
) -> Tuple[Stream, Stream, Stream, float, float, int]:
    """Fixed-point AOGR loop. r_AOGR is fraction of anode outlet recirculated."""
    r = float(np.clip(r_AOGR, 0.0, 0.85))
    recycle = Stream({}, fresh_base.T_C, fresh_base.P_bar, "AOGR")
    last_x: Optional[Dict[str, float]] = None
    preref_duty = 0.0
    n_o2_ion = 0.0
    anode_in = fresh_base
    anode_out = fresh_base

    for it in range(max_iter):
        mixed = Stream(add_moles(fresh_base.moles, recycle.moles), fresh_base.T_C, fresh_base.P_bar, "anode_mixed")
        anode_in, preref_duty = fractional_prereform(mixed, f_preref)
        anode_out, n_o2_ion = anode_electrochemical_step(anode_in, U_f)
        new_recycle_moles = scale_moles(anode_out.moles, r)
        new_x = normalize_moles(new_recycle_moles) if new_recycle_moles else {}
        if last_x is not None:
            species = set(new_x) | set(last_x)
            diff = sum(abs(new_x.get(s, 0.0) - last_x.get(s, 0.0)) for s in species)
            if diff < tol:
                recycle = Stream(new_recycle_moles, anode_out.T_C, anode_out.P_bar, "AOGR")
                purge = Stream(scale_moles(anode_out.moles, 1.0 - r), anode_out.T_C, anode_out.P_bar, "anode_purge")
                return anode_in, anode_out, purge, n_o2_ion, preref_duty, it + 1
        # under-relax recycle molar flows for robustness
        if recycle.moles:
            relaxed = {}
            for s in set(recycle.moles) | set(new_recycle_moles):
                relaxed[s] = 0.5 * recycle.moles.get(s, 0.0) + 0.5 * new_recycle_moles.get(s, 0.0)
            recycle = Stream(relaxed, anode_out.T_C, anode_out.P_bar, "AOGR")
        else:
            recycle = Stream(new_recycle_moles, anode_out.T_C, anode_out.P_bar, "AOGR")
        last_x = new_x

    purge = Stream(scale_moles(anode_out.moles, 1.0 - r), anode_out.T_C, anode_out.P_bar, "anode_purge")
    return anode_in, anode_out, purge, n_o2_ion, preref_duty, max_iter


def cathode_streams(n_o2_ion: float, U_O2_cath: float, T_C: float, P_bar: float) -> Tuple[Stream, Stream]:
    U = float(np.clip(U_O2_cath, 0.05, 0.95))
    n_o2_in = n_o2_ion / U
    n_air = n_o2_in / 0.21
    inlet = Stream({"O2": 0.21 * n_air, "N2": 0.79 * n_air}, T_C, P_bar, "cathode_air_in")
    outlet = Stream({"O2": max(0.0, n_o2_in - n_o2_ion), "N2": 0.79 * n_air}, T_C, P_bar, "cathode_exhaust")
    return inlet, outlet


# -----------------------------------------------------------------------------
# OMR MODEL INTERFACE - NO LOCAL MEMBRANE FLUX LAW
# -----------------------------------------------------------------------------


def parse_omr_vector(x: Any) -> float:
    arr = np.asarray(x, dtype=float).reshape(-1)
    return float(arr[0])


def omr_call(
    T_C: float,
    feed: Stream,
    sweep: Stream,
    A_m2: float,
    sigma: float,
    L_um: float,
    Lc_um: float,
    P_feed_bar: float,
    P_sweep_bar: float,
) -> Dict[str, Any]:
    A_cm2 = float(A_m2) * 1e4
    result = Simulate_OMR(
        float(T_C),
        float(feed.n_mol_s * 60.0),
        composition_string(feed.moles),
        float(P_feed_bar * 1e5),
        float(sweep.n_mol_s * 60.0),
        composition_string(sweep.moles),
        float(P_sweep_bar * 1e5),
        A_cm2,
        float(sigma),
        float(L_um),
        float(Lc_um),
    )
    N_f, x_f, p_o2_f, N_s, x_s, p_o2_s, N_o2, dH, x_comp, conv = result
    xcomp = list(x_comp)
    xf = np.asarray(x_f[0], dtype=float)
    xs = np.asarray(x_s[0], dtype=float)
    nf = parse_omr_vector(N_f) / 60.0
    ns = parse_omr_vector(N_s) / 60.0
    feed_out_moles = {s: nf * float(xf[i]) for i, s in enumerate(xcomp) if float(xf[i]) > 1e-16}
    sweep_out_moles = {s: ns * float(xs[i]) for i, s in enumerate(xcomp) if float(xs[i]) > 1e-16}
    return {
        "feed_out": Stream(feed_out_moles, T_C, P_feed_bar, "OMR_feed_retentate"),
        "sweep_out": Stream(sweep_out_moles, T_C, P_sweep_bar, "OMR_sweep_out"),
        "pO2_feed_Pa": parse_omr_vector(p_o2_f),
        "pO2_sweep_Pa": parse_omr_vector(p_o2_s),
        "N_O2_mol_s": parse_omr_vector(N_o2) / 60.0,
        "dH_kW": parse_omr_vector(dH) / 1000.0,
        "conv": int(round(parse_omr_vector(conv))),
        "area_m2": float(A_m2),
    }


def size_otm_area(
    target_o2_mol_s: float,
    feed: Stream,
    sweep: Stream,
    inp: SystemInputs,
    area_low: float = 1e-4,
    area_high: float = 10000.0,
) -> Dict[str, Any]:
    """
    Robust membrane-area solver using ONLY the upstream open-source OMR model.

    IMPORTANT:
    - OMR_model.py is NOT modified.
    - No homemade OTM flux equation is introduced.
    - Isolated non-converged OMR area points are skipped.
    - Final returned area is always a CONVERGED area that meets the O2 target.
    """

    target = max(0.0, float(target_o2_mol_s))

    cache: Dict[float, Any] = {}

    # ----------------------------------------------------------
    # Safe OMR evaluator
    # ----------------------------------------------------------
    def try_eval(A):
        A = float(A)
        key = round(A, 12)

        if key in cache:
            return cache[key]

        try:
            r = omr_call(
                inp.T_OTM_C,
                feed,
                sweep,
                A,
                inp.sigma_S_m,
                inp.membrane_thickness_um,
                inp.Lc_um,
                inp.P_OTM_feed_bar,
                inp.P_OTM_sweep_bar,
            )

            if (
                r["conv"] != 1
                or not finite(r["N_O2_mol_s"])
                or r["N_O2_mol_s"] < 0.0
            ):
                cache[key] = None
                return None

            cache[key] = r
            return r

        except Exception:
            # Numerical OMR failure at one trial area is NOT automatically
            # treated as physical infeasibility.
            cache[key] = None
            return None

    # ----------------------------------------------------------
    # Zero oxygen requirement
    # ----------------------------------------------------------
    if target <= 1e-14:

        for A in np.logspace(
            math.log10(area_low),
            math.log10(min(area_high, max(area_low * 100.0, 1e-2))),
            20,
        ):
            r = try_eval(A)

            if r is not None:
                r["area_solver_status"] = "ZERO_TARGET"
                return r

        raise RuntimeError(
            "OMR could not obtain a converged solution even for zero-target sizing."
        )

    # ----------------------------------------------------------
    # 1. Robust logarithmic scan
    #
    # More points than the old 18-point scan are used so an
    # isolated OMR numerical failure does not destroy the bracket.
    # ----------------------------------------------------------
    grid = np.logspace(
        math.log10(area_low),
        math.log10(area_high),
        60,
    )

    converged = []

    for A in grid:

        r = try_eval(A)

        if r is None:
            continue

        fval = float(r["N_O2_mol_s"] - target)

        converged.append(
            (float(A), fval, r)
        )

    if not converged:
        raise RuntimeError(
            "No converged OMR area evaluations were found during membrane-area scan."
        )

    # ----------------------------------------------------------
    # Find first CONVERGED area satisfying oxygen requirement.
    # ----------------------------------------------------------
    upper_index = None

    for i, (_, fval, _) in enumerate(converged):

        if fval >= 0.0:
            upper_index = i
            break

    if upper_index is None:

        best_A, best_f, _ = converged[-1]

        raise RuntimeError(
            "OTM physically unable to meet required oxygen target within "
            f"area <= {area_high:g} m2. "
            f"At largest converged area A={best_A:.6g} m2, "
            f"O2 shortfall={-best_f:.6g} mol/s."
        )

    # Smallest converged point already meets target.
    if upper_index == 0:

        res = converged[0][2].copy()

        res["area_solver_status"] = "ROBUST_EDGE_ACCEPT"
        res["O2_target_mol_s"] = target
        res["O2_target_error_mol_s"] = (
            res["N_O2_mol_s"] - target
        )

        return res

    # ----------------------------------------------------------
    # We now have a valid converged bracket:
    #
    # lower area -> insufficient O2
    # upper area -> sufficient O2
    # ----------------------------------------------------------
    A_lo, f_lo, r_lo = converged[upper_index - 1]
    A_hi, f_hi, r_hi = converged[upper_index]

    # ----------------------------------------------------------
    # 2. Robust refinement
    #
    # Do NOT use scipy brentq here because brentq fails if one
    # intermediate OMR call itself does not converge.
    #
    # Instead use geometric bisection and simply skip isolated
    # non-converged trial points.
    # ----------------------------------------------------------
    for _ in range(50):

        if A_hi <= A_lo:
            break

        # Relative membrane-area convergence criterion
        if (
            abs(A_hi - A_lo)
            / max(A_hi, 1e-12)
            < 1e-5
        ):
            break

        # Geometric midpoint is more suitable because membrane
        # area is searched over several orders of magnitude.
        A_mid = math.sqrt(A_lo * A_hi)

        r_mid = try_eval(A_mid)

        if r_mid is None:

            # Try two nearby interior points rather than failing
            # the entire integrated simulation.
            A_left = math.sqrt(A_lo * A_mid)
            A_right = math.sqrt(A_mid * A_hi)

            candidates = []

            for A_try in (A_left, A_right):

                r_try = try_eval(A_try)

                if r_try is not None:

                    f_try = (
                        float(r_try["N_O2_mol_s"])
                        - target
                    )

                    candidates.append(
                        (A_try, f_try, r_try)
                    )

            if not candidates:
                # Numerical non-convergence region.
                # Keep the already-converged conservative upper
                # solution rather than inventing OTM physics.
                break

            # Process candidates from low area to high area.
            candidates.sort(
                key=lambda x: x[0]
            )

            updated = False

            for A_try, f_try, r_try in candidates:

                if f_try >= 0.0:

                    if A_try < A_hi:
                        A_hi = A_try
                        f_hi = f_try
                        r_hi = r_try
                        updated = True

                else:

                    if A_try > A_lo:
                        A_lo = A_try
                        f_lo = f_try
                        r_lo = r_try
                        updated = True

            if not updated:
                break

            continue

        # Normal successful midpoint
        f_mid = (
            float(r_mid["N_O2_mol_s"])
            - target
        )

        if f_mid >= 0.0:

            # Midpoint supplies enough oxygen:
            # move the upper bound downward.
            A_hi = A_mid
            f_hi = f_mid
            r_hi = r_mid

        else:

            # Midpoint supplies insufficient oxygen:
            # move the lower bound upward.
            A_lo = A_mid
            f_lo = f_mid
            r_lo = r_mid

    # ----------------------------------------------------------
    # Always return the CONVERGED UPPER solution.
    #
    # This is conservative:
    # O2 supplied >= O2 required.
    # ----------------------------------------------------------
    res = r_hi.copy()

    res["area_solver_status"] = "ROBUST_BISECTION_PASS"

    res["O2_target_mol_s"] = target

    res["O2_target_error_mol_s"] = (
        float(res["N_O2_mol_s"])
        - target
    )

    # Final safety check
    if (
        res["conv"] != 1
        or not finite(res["N_O2_mol_s"])
        or res["N_O2_mol_s"] < target
    ):
        raise RuntimeError(
            "Robust OTM area solver ended without a converged "
            "oxygen-sufficient membrane area."
        )

    return res


# -----------------------------------------------------------------------------
# COMPRESSION / BOP OPEN-SOURCE BACKENDS
# -----------------------------------------------------------------------------


def coolprop_compressor_power_kW(fluid: str, mdot_kg_s: float, T_in_C: float, P_in_bar: float, P_out_bar: float, eta_is: float) -> Tuple[float, str]:
    if mdot_kg_s <= EPS or P_out_bar <= P_in_bar * (1.0 + 1e-9):
        return 0.0, "NONE"
    try:
        Tin = T_in_C + 273.15
        p1 = P_in_bar * 1e5
        p2 = P_out_bar * 1e5
        h1 = PropsSI("H", "T", Tin, "P", p1, fluid)
        s1 = PropsSI("S", "T", Tin, "P", p1, fluid)
        h2s = PropsSI("H", "P", p2, "S", s1, fluid)
        h2 = h1 + (h2s - h1) / max(eta_is, 0.2)
        return max(0.0, mdot_kg_s * (h2 - h1) / 1000.0), "COOLPROP"
    except Exception as e:
        # Ideal-gas fallback keeps runs executable while exposing backend status.
        try:
            if fluid.lower() == "air":
                MW = 0.028965
            elif fluid.lower() in ("co2", "carbondioxide", "carbon dioxide"):
                MW = 0.0440095
            else:
                MW = 0.029
            n = mdot_kg_s / MW
            w = n * R_J_MOL_K * (T_in_C + 273.15) * math.log(P_out_bar / P_in_bar) / max(eta_is, 0.2)
            return max(0.0, w / 1000.0), f"IDEAL_FALLBACK:{type(e).__name__}"
        except Exception:
            return float("nan"), f"FAILED:{type(e).__name__}"


def ideal_gas_compression_power_kW(n_mol_s: float, T_C: float, P1_bar: float, P2_bar: float, eta: float) -> float:
    if n_mol_s <= EPS or P2_bar <= P1_bar:
        return 0.0
    return n_mol_s * R_J_MOL_K * (T_C + 273.15) * math.log(P2_bar / P1_bar) / max(eta, 0.2) / 1000.0


def co2_multistage_power_kW(mdot_kg_s: float, T_in_C: float, P1_bar: float, P2_bar: float, eta_is: float, n_stages: int = 4) -> Tuple[float, str]:
    if mdot_kg_s <= EPS or P2_bar <= P1_bar:
        return 0.0, "NONE"
    try:
        ratio = (P2_bar / P1_bar) ** (1.0 / n_stages)
        total = 0.0
        p = P1_bar
        Tstage = max(T_in_C, 30.0)
        for _ in range(n_stages):
            p2 = min(P2_bar, p * ratio)
            h1 = PropsSI("H", "T", Tstage + 273.15, "P", p * 1e5, "CO2")
            s1 = PropsSI("S", "T", Tstage + 273.15, "P", p * 1e5, "CO2")
            h2s = PropsSI("H", "P", p2 * 1e5, "S", s1, "CO2")
            total += mdot_kg_s * (h2s - h1) / max(eta_is, 0.2) / 1000.0
            p = p2
        return max(0.0, total), "COOLPROP_MULTISTAGE"
    except Exception as e:
        # Workbook development-reference fallback: 85 kWh/tCO2.
        return mdot_kg_s * 3600.0 / 1000.0 * 85.0, f"WORKBOOK_85kWh_t_FALLBACK:{type(e).__name__}"


def tespy_air_compressor_crosscheck(mdot_kg_s: float, T_in_C: float, P1_bar: float, P2_bar: float, eta_is: float) -> Tuple[float, str]:
    """Independent TESPy compressor cross-check using SI units only.

    Earlier versions attempted to set network defaults to bar/degC. That is
    version-sensitive across TESPy releases and can make ``p=1, T=25`` be
    interpreted as 1 Pa and 25 K. This implementation avoids that ambiguity
    completely by passing Pa and K, TESPy's native SI defaults.
    """
    if mdot_kg_s <= EPS or P2_bar <= P1_bar:
        return 0.0, "NOT_REQUIRED"
    try:
        from tespy.networks import Network
        from tespy.components import Source, Sink, Compressor
        from tespy.connections import Connection

        nw = Network(iterinfo=False)
        so = Source("air source")
        comp = Compressor("air compressor")
        si = Sink("air sink")
        c1 = Connection(so, "out1", comp, "in1", label="air in")
        c2 = Connection(comp, "out1", si, "in1", label="air out")
        nw.add_conns(c1, c2)

        # Native SI units: pressure Pa, temperature K, mass flow kg/s.
        c1.set_attr(
            fluid={"air": 1.0},
            m=float(mdot_kg_s),
            p=float(P1_bar) * 1e5,
            T=float(T_in_C) + 273.15,
        )
        c2.set_attr(p=float(P2_bar) * 1e5)
        comp.set_attr(eta_s=float(eta_is))
        nw.solve("design")
        if hasattr(nw, "assert_convergence"):
            nw.assert_convergence()
        power_W = float(comp.P.val)
        return abs(power_W) / 1000.0, "TESPY_SI"
    except Exception as e:
        return float("nan"), f"TESPY_FAILED:{type(e).__name__}:{e}"


# -----------------------------------------------------------------------------
# AFTERBURNER / CONDENSER / CCS
# -----------------------------------------------------------------------------


def afterburner(stream: Stream, oxidant: str, lambda_excess: float, T_mix_C: float) -> Tuple[Stream, Dict[str, float], Stream]:
    demand = stoich_o2_demand_mol_s(stream.moles)
    o2_supply = demand * (1.0 + max(0.0, lambda_excess))
    if oxidant == "AIR":
        n_air = o2_supply / 0.21 if o2_supply > 0 else 0.0
        ox_moles = {"O2": 0.21 * n_air, "N2": 0.79 * n_air}
        ox_stream = Stream(ox_moles, 25.0, 1.0, "afterburner_air")
    elif oxidant == "PURE_O2":
        ox_moles = {"O2": o2_supply}
        ox_stream = Stream(ox_moles, 25.0, 1.0, "external_O2")
    elif oxidant == "NONE":
        ox_moles = {}
        ox_stream = Stream({}, 25.0, 1.0, "no_external_oxidant")
    else:
        raise ValueError(oxidant)

    mixed = Stream(add_moles(stream.moles, ox_moles), T_mix_C, max(stream.P_bar, 1.0), "afterburner_mix")
    H_before = stream_enthalpy_kW(mixed)
    out = equilibrate_stream(mixed, "HP")
    H_after = stream_enthalpy_kW(out)
    return out, {
        "O2_demand_mol_s": demand,
        "O2_external_mol_s": o2_supply if oxidant != "NONE" else 0.0,
        "afterburner_T_ad_C": out.T_C,
        "afterburner_enthalpy_change_kW": H_after - H_before,
    }, ox_stream


def condenser_separate_water(stream: Stream, T_cond_C: float, P_bar: float = 1.0) -> Tuple[Stream, float, float]:
    """Cool to T_cond and condense water to saturation using CoolProp Psat."""
    m = dict(stream.moles)
    n_h2o = m.pop("H2O", 0.0)
    n_dry = sum(m.values())
    try:
        psat = PropsSI("P", "T", T_cond_C + 273.15, "Q", 0, "Water") / 1e5
        ysat = min(0.95, max(0.0, psat / max(P_bar, 1e-6)))
    except Exception:
        # 25 C approximately 0.0313 bar; Antoine fallback near ambient.
        psat = 0.0313 * math.exp(0.06 * (T_cond_C - 25.0))
        ysat = min(0.95, max(0.0, psat / max(P_bar, 1e-6)))
    n_vap_cap = ysat / max(1.0 - ysat, EPS) * n_dry
    n_vap = min(n_h2o, n_vap_cap)
    n_liq = max(0.0, n_h2o - n_vap)
    gas_moles = dict(m)
    if n_vap > EPS:
        gas_moles["H2O"] = n_vap
    return Stream(gas_moles, T_cond_C, P_bar, "post_condenser_gas"), n_liq, psat


def liquid_water_enthalpy_kW(n_mol_s: float, T_C: float) -> float:
    if n_mol_s <= EPS:
        return 0.0
    gas = ct.Solution("gri30.yaml")
    gas.TPX = T_C + 273.15, 1e5, "H2O:1"
    h_gas_J_mol = float(gas.enthalpy_mole) / 1000.0
    try:
        h_liq = PropsSI("H", "T", T_C + 273.15, "Q", 0, "Water")
        h_vap = PropsSI("H", "T", T_C + 273.15, "Q", 1, "Water")
        delta_J_mol = (h_liq - h_vap) * species_mw_kg_per_mol("H2O")
    except Exception:
        delta_J_mol = -2440000.0 * species_mw_kg_per_mol("H2O")
    return n_mol_s * (h_gas_J_mol + delta_J_mol) / 1000.0


def compressed_co2_enthalpy_kW(n_mol_s: float, T_C: float, P_final_bar: float) -> float:
    if n_mol_s <= EPS:
        return 0.0
    gas = ct.Solution("gri30.yaml")
    gas.TPX = T_C + 273.15, 1e5, "CO2:1"
    h_ref_J_mol = float(gas.enthalpy_mole) / 1000.0
    try:
        h1 = PropsSI("H", "T", T_C + 273.15, "P", 1e5, "CO2")
        h2 = PropsSI("H", "T", T_C + 273.15, "P", P_final_bar * 1e5, "CO2")
        delta = (h2 - h1) * species_mw_kg_per_mol("CO2")
    except Exception:
        delta = 0.0
    return n_mol_s * (h_ref_J_mol + delta) / 1000.0


# -----------------------------------------------------------------------------
# CASE INPUT BUILDING
# -----------------------------------------------------------------------------


def fuel_flow_from_lhv(data: WorkbookData, fuel: str, Q_kW: float, x_ch4_bio: float) -> Tuple[float, float, float]:
    row = data.fuel_props[fuel]
    if fuel == "Biogas" and abs(x_ch4_bio - 0.6) > 1e-9:
        # Scale mixture LHV consistently with CH4 mass contribution using Cantera MW.
        mw_ch4 = species_mw_kg_per_mol("CH4")
        mw_co2 = species_mw_kg_per_mol("CO2")
        mw_mix = x_ch4_bio * mw_ch4 + (1.0 - x_ch4_bio) * mw_co2
        # 50 MJ/kg methane times methane mass fraction.
        lhv = 50.0 * (x_ch4_bio * mw_ch4 / mw_mix)
        mw_kg_mol = mw_mix
    else:
        lhv = float(row["LHV_MJ_kg"])
        mw_kg_mol = float(row["Molecular_Weight_kg_kmol"]) / 1000.0
    mdot = Q_kW / (lhv * 1000.0)  # kg/s
    ndot = mdot / mw_kg_mol
    return mdot, ndot, lhv


def default_system_inputs(data: WorkbookData, fuel: str, configuration: str, overrides: Optional[Mapping[str, Any]] = None) -> SystemInputs:
    o = dict(overrides or {})
    config = configuration.upper()
    if config == "C3":
        r_aogr = float(data.model_value("FUEL-004"))
        r_co2 = float(data.model_value("FUEL-005"))
    elif config == "C4":
        r_aogr = float(data.model_value("FUEL-004"))
        # V8 baseline cases use 0.25 for C4; workbook Base is 0.15.
        r_co2 = 0.25
    else:
        r_aogr = 0.0
        r_co2 = 0.0

    feed_mode = "COMPRESSED_AIR" if config == "C2_AIR_SENS" else str(data.model_value("OTM-009", default="SOFC_CATHODE_EXHAUST"))
    T_otm = float(data.model_value("OTM-002")) if config in {"C2", "C3", "C4", "C2_AIR_SENS"} else float(data.model_value("OTM-002"))

    vals = dict(
        fuel=fuel,
        configuration=config,
        Q_LHV_kW=float(data.model_value("SYS-001")),
        T_SOFC_C=float(data.model_value("SOFC-001")),
        P_sys_bar=float(data.model_value("SOFC-002")),
        S_C=float(data.model_value("FUEL-002")),
        U_f=float(data.model_value("SOFC-003")),
        j_A_cm2=float(data.model_value("SOFC-004")),
        U_O2_cath=float(data.model_value("SOFC-005")),
        f_preref=float(data.model_value("FUEL-003")),
        r_AOGR=r_aogr,
        r_CO2=r_co2,
        T_OTM_C=T_otm,
        P_OTM_feed_bar=float(data.model_value("OTM-003")),
        P_OTM_sweep_bar=float(data.model_value("OTM-004")),
        OTM_feed_mode=feed_mode,
        lambda_excess=float(data.model_value("AF-001")),
        eps_HR=float(data.model_value("HR-001")),
        T_cond_C=float(data.model_value("CCS-001")),
        P_CO2_final_bar=float(data.model_value("CCS-002")),
        eta_is=float(data.model_value("CCS-003")),
        eta_inv=float(data.model_value("SOFC-011")),
        biogas_ch4_fraction=float(data.model_value("FUEL-001", default=0.6)),
        sigma_S_m=float(data.model_value("OTM-005")),
        membrane_thickness_um=float(data.model_value("OTM-006")),
        Lc_um=float(data.model_value("OTM-007")),
        O2_recovery_target=float(data.model_value("OTM-010", default=0.75)),
    )
    for k, v in o.items():
        if k in vals:
            vals[k] = v
    return SystemInputs(**vals)


# -----------------------------------------------------------------------------
# INTEGRATED 0D SIMULATION
# -----------------------------------------------------------------------------

# V1.0.5 PATCH GOVERNANCE
# -----------------------
# There is ONE feasibility definition for both the plant simulator and NSGA-II.
# pymoo convention: every inequality g <= 0 is feasible.
FEASIBILITY_CONSTRAINT_NAMES = (
    "cell_voltage_low",
    "cell_voltage_high",
    "current_density_limit",
    "positive_net_power",
    "mass_balance",
    "element_balance",
    "energy_balance",
    "carbon_activity",
    "residual_combustibles",
    "co2_capture",
    "dry_co2_purity",
    "omr_convergence",
)


def normalized_residual_combustible_fraction(pre_oxidation_o2_demand: float, residual_o2_demand: float) -> float:
    """Return residual chemical-fuel fraction using the PRE-oxidation demand.

    This is deliberately separate and unit-testable so the historical V1.0.3
    ~0.7071 normalization bug cannot silently return.
    """
    pre = float(pre_oxidation_o2_demand)
    residual = float(residual_o2_demand)
    if pre <= 1.0e-12:
        return 0.0 if residual <= 1.0e-12 else float("inf")
    return residual / pre


def run_v105_patch_selftests(logger: logging.Logger) -> None:
    """Fast release-gate tests for the V1.0.5 surgical patches."""
    # Residual normalization regression: a tiny post-oxidation demand must stay tiny.
    r = normalized_residual_combustible_fraction(0.05, 5.0e-8)
    if not (0.0 <= r < 1.0e-4):
        raise RuntimeError(f"V1.0.5 self-test failed: residual normalization={r}")

    # Central feasibility helper must accept a clean OTM case.
    probe = {
        "Configuration": "C2", "OTM_active": True,
        "V_cell_V": 0.75, "j_A_cm2": 0.5, "j_lim_A_cm2": 1.5,
        "P_net_kW": 45.0, "Mass_balance_error_pct": 0.01,
        "Max_element_error_pct": 0.01, "Energy_balance_error_pct": 0.5,
        "aC_max": 0.10, "Residual_combustible_fraction": 1.0e-6,
        "CO2_capture_rate": 0.99, "Dry_CO2_purity": 0.98, "OMR_conv": 1,
    }
    g, failures = integrated_feasibility_constraints(probe)
    if failures or not all(float(v) <= 0.0 for v in g.values()):
        raise RuntimeError(f"V1.0.5 self-test failed: clean feasibility probe rejected: {failures}")

    # The historical 0.7071 residual must be rejected explicitly.
    probe["Residual_combustible_fraction"] = 0.7071
    g, failures = integrated_feasibility_constraints(probe)
    if g["residual_combustibles"] <= 0.0 or not any("residual_combustibles" in x for x in failures):
        raise RuntimeError("V1.0.5 self-test failed: residual-combustible gate not active.")

    if len(FEASIBILITY_CONSTRAINT_NAMES) != 12:
        raise RuntimeError("V1.0.5 self-test failed: feasibility constraint count changed.")

    logger.info("V1.0.5 patch self-tests: PASS | residual normalization + shared feasibility gate")


def integrated_feasibility_constraints(res: Mapping[str, Any]) -> Tuple[Dict[str, float], List[str]]:
    """Return the single authoritative integrated-plant feasibility definition.

    The exact same function is called by ``simulate_integrated_case`` and
    NSGA-II. This prevents the optimizer from calling a point feasible when the
    plant simulator calls the same point infeasible.
    """
    cfg = str(res.get("Configuration", "")).upper()
    otm_active = bool(res.get("OTM_active", cfg in {"C2", "C3", "C4", "C2_AIR_SENS"}))
    capture_required = cfg != "C0"

    def num(key: str, bad: float = 1.0e6) -> float:
        try:
            value = float(res.get(key, float("nan")))
        except Exception:
            return bad
        return value if math.isfinite(value) else bad

    V = num("V_cell_V")
    j = num("j_A_cm2")
    jlim = num("j_lim_A_cm2")
    pnet = num("P_net_kW", bad=-1.0e6)
    mass_error = num("Mass_balance_error_pct")
    element_error = num("Max_element_error_pct")
    energy_error = num("Energy_balance_error_pct")
    aC = num("aC_max")
    residual = num("Residual_combustible_fraction")
    ccr = num("CO2_capture_rate", bad=-1.0e6)
    purity = num("Dry_CO2_purity", bad=-1.0e6)
    omr_conv = num("OMR_conv", bad=-1.0e6)

    g: Dict[str, float] = {
        "cell_voltage_low": 0.45 - V,
        "cell_voltage_high": V - 1.20,
        "current_density_limit": j - jlim,
        "positive_net_power": 1.0e-9 - pnet,
        "mass_balance": mass_error - 0.10,
        "element_balance": element_error - 0.10,
        "energy_balance": energy_error - 1.00,
        "carbon_activity": aC - 0.95,
        "residual_combustibles": residual - 0.01,
        "co2_capture": (0.95 - ccr) if capture_required else -1.0,
        "dry_co2_purity": (0.95 - purity) if capture_required else -1.0,
        "omr_convergence": (abs(omr_conv - 1.0) - 0.1) if otm_active else -1.0,
    }

    for key, value in list(g.items()):
        if not math.isfinite(float(value)):
            g[key] = 1.0e6

    failures: List[str] = []
    if g["cell_voltage_low"] > 0 or g["cell_voltage_high"] > 0:
        failures.append(f"cell_voltage={V:.6g}V")
    if g["current_density_limit"] > 0:
        failures.append(f"j>=jlim({j:.6g}>={jlim:.6g})")
    if g["positive_net_power"] > 0:
        failures.append(f"Pnet={pnet:.6g}kW")
    if g["mass_balance"] > 0:
        failures.append(f"mass_error={mass_error:.6g}%")
    if g["element_balance"] > 0:
        failures.append(f"element_error={element_error:.6g}%")
    if g["energy_balance"] > 0:
        failures.append(f"energy_error={energy_error:.6g}%")
    if g["carbon_activity"] > 0:
        failures.append(f"aC={aC:.6g}")
    if g["residual_combustibles"] > 0:
        failures.append(f"residual_combustibles={residual:.6g}")
    if g["co2_capture"] > 0:
        failures.append(f"CO2_capture={ccr:.6g}")
    if g["dry_co2_purity"] > 0:
        failures.append(f"dry_CO2_purity={purity:.6g}")
    if g["omr_convergence"] > 0:
        failures.append(f"OMR_conv={omr_conv:.6g}")

    return g, failures


def simulate_integrated_case(
    data: WorkbookData,
    inp: SystemInputs,
    echem: ElectrochemParams,
    echem_overrides: Optional[Mapping[str, float]] = None,
    return_streams: bool = False,
) -> Dict[str, Any]:
    t0 = time.time()
    result: Dict[str, Any] = {
        "Script_Version": SCRIPT_VERSION,
        "Fuel": inp.fuel,
        "Configuration": inp.configuration,
        "Status": "STARTED",
        "Failure": "",
    }
    streams_for_debug: Dict[str, Stream] = {}
    try:
        # Apply UQ overrides to electrochemical parameters without altering the frozen base object.
        ep = dataclasses.replace(echem)
        for k, v in (echem_overrides or {}).items():
            if hasattr(ep, k):
                setattr(ep, k, float(v))

        mdot_fuel, ndot_fuel, lhv = fuel_flow_from_lhv(data, inp.fuel, inp.Q_LHV_kW, inp.biogas_ch4_fraction)
        fresh_fuel = fresh_fuel_moles(inp.fuel, ndot_fuel, inp.biogas_ch4_fraction)
        fresh_carbon = total_fresh_carbon_mol_s(fresh_fuel)
        hc_carbon = hydrocarbon_carbon_mol_s(inp.fuel, ndot_fuel, inp.biogas_ch4_fraction)
        steam_moles = inp.S_C * hc_carbon

        # Steady-state purified CO2 recycle approximation: r/(1-r) times fresh carbon.
        rco2 = float(np.clip(inp.r_CO2, 0.0, 0.8))
        n_co2_recycle = (rco2 / max(1.0 - rco2, EPS)) * fresh_carbon if rco2 > 0 else 0.0
        fresh_base_moles = add_moles(fresh_fuel, {"H2O": steam_moles}, {"CO2": n_co2_recycle})
        fresh_base = Stream(fresh_base_moles, inp.T_SOFC_C, inp.P_sys_bar, "fresh_anode_feed")
        streams_for_debug["fresh_anode_feed"] = fresh_base

        anode_in, anode_out, anode_purge, n_o2_ion, preref_duty, aogr_iters = build_anode_with_recycle(
            fresh_base, inp.U_f, inp.f_preref, inp.r_AOGR
        )
        streams_for_debug.update({"anode_in": anode_in, "anode_out": anode_out, "anode_purge": anode_purge})

        # V1.0.5 FIX: freeze the ORIGINAL combustible oxygen-equivalent demand
        # before any OTM oxygen or external afterburner oxidant is introduced.
        pre_oxidation_o2_demand = stoich_o2_demand_mol_s(anode_purge.moles)

        cath_in, cath_out = cathode_streams(n_o2_ion, inp.U_O2_cath, inp.T_SOFC_C, inp.P_sys_bar)
        streams_for_debug.update({"cathode_in": cath_in, "cathode_out": cath_out})
        x_cath_out = cath_out.normalized()
        avg_o2_frac = math.sqrt(max(1e-12, 0.21) * max(1e-12, x_cath_out.get("O2", 1e-12)))

        vdat = cell_voltage(inp.T_SOFC_C, inp.P_sys_bar, inp.j_A_cm2, anode_in.moles, avg_o2_frac, ep)
        I_A = 4.0 * F_C_MOL * n_o2_ion
        active_area_cm2 = I_A / max(inp.j_A_cm2, EPS)
        P_stack_DC_kW = I_A * vdat["V_cell_V"] / 1000.0
        P_stack_AC_kW = P_stack_DC_kW * inp.eta_inv

        carbon = carbon_activity(anode_in)
        try:
            carbon_solid = equilibrium_solid_carbon_mol(anode_in)
        except Exception:
            carbon_solid = float("nan")

        # Base BOP pressure penalties.
        ambient_C = float(data.model_value("SYS-002", default=25.0))
        cath_air_mdot = stream_mass_kg_s(Stream(cath_in.moles, ambient_C, 1.0, "ambient_cathode_air"))
        P_cath_comp, cath_comp_backend = coolprop_compressor_power_kW("Air", cath_air_mdot, ambient_C, 1.0, inp.P_sys_bar, inp.eta_is)
        P_fuel_comp = ideal_gas_compression_power_kW(ndot_fuel, ambient_C, 1.0, inp.P_sys_bar, inp.eta_is)

        config = inp.configuration.upper()
        otm_active = config in {"C2", "C3", "C4", "C2_AIR_SENS"}
        P_otm_feed_comp = 0.0
        P_vac = 0.0
        omr = None
        otm_feed = None
        sweep_to_afterburner = anode_purge
        retentate_outputs: List[Stream] = []
        external_oxidant = Stream({}, ambient_C, 1.0, "none")
        after_info = {}

        if otm_active:
            target_o2 = pre_oxidation_o2_demand * (1.0 + inp.lambda_excess)
            if inp.OTM_feed_mode.upper() == "SOFC_CATHODE_EXHAUST":
                # Upstream OMR is isothermal at T_OTM. Composition is preserved during sensible preheating.
                otm_feed = Stream(dict(cath_out.moles), inp.T_OTM_C, inp.P_OTM_feed_bar, "OTM_cathode_exhaust_feed")
                if inp.P_OTM_feed_bar > inp.P_sys_bar:
                    mdot = stream_mass_kg_s(Stream(cath_out.moles, ambient_C, inp.P_sys_bar, "cath_booster_basis"))
                    P_otm_feed_comp, _ = coolprop_compressor_power_kW("Air", mdot, ambient_C, inp.P_sys_bar, inp.P_OTM_feed_bar, inp.eta_is)
            else:
                # Supply enough dry air for the target at the requested nominal recovery.
                n_o2_feed = target_o2 / max(inp.O2_recovery_target, 0.05)
                n_air = n_o2_feed / 0.21
                otm_feed = Stream({"O2": 0.21*n_air, "N2": 0.79*n_air}, inp.T_OTM_C, inp.P_OTM_feed_bar, "OTM_compressed_air_feed")
                mdot = stream_mass_kg_s(Stream(otm_feed.moles, ambient_C, 1.0, "OTM_ambient_air"))
                P_otm_feed_comp, _ = coolprop_compressor_power_kW("Air", mdot, ambient_C, 1.0, inp.P_OTM_feed_bar, inp.eta_is)
                # SOFC cathode exhaust bypasses the OTM in this sensitivity configuration.
                retentate_outputs.append(cath_out)

            otm_sweep = Stream(dict(anode_purge.moles), inp.T_OTM_C, inp.P_OTM_sweep_bar, "OTM_reactive_sweep")
            omr = size_otm_area(target_o2, otm_feed, otm_sweep, inp)
            retentate_outputs.append(omr["feed_out"])
            sweep_to_afterburner = omr["sweep_out"]
            if inp.P_OTM_sweep_bar < 1.0:
                P_vac = ideal_gas_compression_power_kW(
                    omr["sweep_out"].n_mol_s, inp.T_OTM_C, inp.P_OTM_sweep_bar, 1.0, inp.vacuum_efficiency
                )
            # OMR is sized to transfer total required oxygen. Downstream burner is a polishing equilibrium block.
            after_out, after_info, external_oxidant = afterburner(
                sweep_to_afterburner, "NONE", 0.0, inp.T_OTM_C
            )
        elif config == "C1":
            after_out, after_info, external_oxidant = afterburner(
                anode_purge, "PURE_O2", inp.lambda_excess, inp.T_SOFC_C
            )
            retentate_outputs.append(cath_out)
        else:  # C0
            after_out, after_info, external_oxidant = afterburner(
                anode_purge, "AIR", inp.lambda_excess, inp.T_SOFC_C
            )
            retentate_outputs.append(cath_out)

        streams_for_debug["afterburner_out"] = after_out
        for i, s in enumerate(retentate_outputs):
            streams_for_debug[f"retentate_{i}"] = s
        if external_oxidant.n_mol_s > EPS:
            streams_for_debug["external_oxidant"] = external_oxidant

        # Water separation.
        post_cond, n_water_liq, psat = condenser_separate_water(after_out, inp.T_cond_C, 1.0)
        streams_for_debug["post_cond_raw"] = post_cond

        # Internal CO2 recycle is removed from the boundary product stream.
        boundary_post_cond_moles = dict(post_cond.moles)
        if n_co2_recycle > 0:
            boundary_post_cond_moles = subtract_species(boundary_post_cond_moles, "CO2", n_co2_recycle)
        boundary_post_cond = Stream(boundary_post_cond_moles, inp.T_cond_C, 1.0, "post_cond_boundary")

        dry_moles = {k: v for k, v in boundary_post_cond.moles.items() if k != "H2O"}
        n_dry = sum(dry_moles.values())
        dry_co2_purity = dry_moles.get("CO2", 0.0) / max(n_dry, EPS)

        if config == "C0":
            captured_co2 = 0.0
            vent_moles = dict(boundary_post_cond.moles)
        else:
            captured_co2 = max(0.0, boundary_post_cond.moles.get("CO2", 0.0))
            vent_moles = dict(boundary_post_cond.moles)
            vent_moles.pop("CO2", None)
        vent = Stream(vent_moles, inp.T_cond_C, 1.0, "vent_nonCO2")
        streams_for_debug["vent"] = vent

        co2_mdot = captured_co2 * species_mw_kg_per_mol("CO2")
        P_co2_comp, co2_backend = co2_multistage_power_kW(co2_mdot, inp.T_cond_C, 1.0, inp.P_CO2_final_bar, inp.eta_is)

        # Conventional oxidant penalties. C0 afterburner air must be compressed to
        # the burner/system pressure. C1 pure O2 uses the workbook's conventional
        # oxygen-production specific-energy benchmark (base 0.34 kWh/kgO2).
        P_afterburner_air_comp = 0.0
        P_external_O2_prod = 0.0
        if config == "C0" and external_oxidant.n_mol_s > EPS:
            mdot_ab_air = stream_mass_kg_s(Stream(external_oxidant.moles, ambient_C, 1.0, "AB_air_power_basis"))
            P_afterburner_air_comp, _ = coolprop_compressor_power_kW(
                "Air", mdot_ab_air, ambient_C, 1.0, max(inp.P_sys_bar, 1.0), inp.eta_is
            )
        elif config == "C1" and external_oxidant.n_mol_s > EPS:
            o2_specific_energy = float(data.uncertainty.get("oxygen_specific_energy", {}).get("Base", 0.34))
            o2_mdot = external_oxidant.moles.get("O2", 0.0) * species_mw_kg_per_mol("O2")
            P_external_O2_prod = o2_mdot * 3600.0 * o2_specific_energy

        P_aux_kW = sum([
            P_cath_comp, P_fuel_comp, P_otm_feed_comp, P_vac, P_co2_comp,
            P_afterburner_air_comp, P_external_O2_prod
        ])
        P_net_kW = P_stack_AC_kW - P_aux_kW

        # System boundary mass and elemental closure.
        input_streams: List[Stream] = [
            Stream(fresh_fuel, ambient_C, 1.0, "fresh_fuel_boundary"),
            Stream({"H2O": steam_moles}, ambient_C, 1.0, "steam_boundary"),
            Stream(cath_in.moles, ambient_C, 1.0, "cathode_air_boundary"),
        ]
        if config == "C0" and external_oxidant.n_mol_s > EPS:
            input_streams.append(external_oxidant)
        if config == "C1" and external_oxidant.n_mol_s > EPS:
            input_streams.append(external_oxidant)
        if otm_active and inp.OTM_feed_mode.upper() == "COMPRESSED_AIR":
            # OTM air is additional to cathode air.
            input_streams.append(Stream(otm_feed.moles, ambient_C, 1.0, "OTM_air_boundary"))

        output_gas_streams = list(retentate_outputs) + [vent]
        if config == "C0":
            # CO2 remains in vent for the noncapture reference.
            pass
        else:
            # Pure compressed CO2 is treated separately in mass/energy ledger.
            pass

        mass_in = sum(stream_mass_kg_s(s) for s in input_streams)
        mass_out_gas = sum(stream_mass_kg_s(s) for s in output_gas_streams)
        mass_water = n_water_liq * species_mw_kg_per_mol("H2O")
        mass_co2 = co2_mdot if config != "C0" else 0.0
        mass_out = mass_out_gas + mass_water + mass_co2
        mass_err = abs(mass_in - mass_out) / max(abs(mass_in), EPS) * 100.0

        elem_in = {e: 0.0 for e in ["C", "H", "O", "N", "Ar"]}
        elem_out = {e: 0.0 for e in elem_in}
        for s in input_streams:
            et = element_totals(s.moles)
            for e in elem_in:
                elem_in[e] += et[e]
        for s in output_gas_streams:
            et = element_totals(s.moles)
            for e in elem_out:
                elem_out[e] += et[e]
        elem_out["H"] += 2.0 * n_water_liq
        elem_out["O"] += 1.0 * n_water_liq
        if config != "C0":
            elem_out["C"] += captured_co2
            elem_out["O"] += 2.0 * captured_co2
        elem_errs = {e: abs(elem_in[e] - elem_out[e]) / max(abs(elem_in[e]), EPS) * 100.0 if abs(elem_in[e]) > EPS else 0.0 for e in elem_in}
        max_elem_err = max(elem_errs.values())

        # Carbon capture / emissions.
        ccr = captured_co2 / max(fresh_carbon, EPS) if config != "C0" else 0.0
        uncaptured_c = max(0.0, fresh_carbon - captured_co2)
        uncaptured_co2_kg_s_gross = uncaptured_c * species_mw_kg_per_mol("CO2")
        fossil_fraction = BIOGAS_FOSSIL_CARBON_FRACTION if inp.fuel == "Biogas" else 1.0
        uncaptured_co2_kg_s_fossil = uncaptured_co2_kg_s_gross * fossil_fraction
        specific_co2 = uncaptured_co2_kg_s_gross * 3600.0 / max(P_net_kW, EPS) if P_net_kW > 0 else float("inf")
        specific_fossil_co2 = uncaptured_co2_kg_s_fossil * 3600.0 / max(P_net_kW, EPS) if P_net_kW > 0 else float("inf")

        # ------------------------------------------------------------------
        # V1.0.5 FIX: INDEPENDENT FIRST-LAW COMPONENT LEDGER
        # ------------------------------------------------------------------
        # Sign convention: Q_component > 0 means heat supplied TO a component;
        # Q_component < 0 means heat rejected FROM a component.  Unlike V1.0.3,
        # Q is NOT defined from the final system residual.  Each duty is assembled
        # independently, then the overall residual is calculated afterwards.
        H_in = sum(stream_enthalpy_kW(s) for s in input_streams)
        H_out_gas = sum(stream_enthalpy_kW(s) for s in output_gas_streams)
        H_water = liquid_water_enthalpy_kW(n_water_liq, inp.T_cond_C)
        H_co2 = compressed_co2_enthalpy_kW(captured_co2, inp.T_cond_C, inp.P_CO2_final_bar) if config != "C0" else 0.0
        H_out = H_out_gas + H_water + H_co2

        # C1 external O2 production is an upstream electricity penalty.  Its ASU
        # air/N2 material streams are not explicitly inside this thermodynamic
        # boundary, therefore strict first-law closure uses core plant net power.
        P_net_core_kW = P_net_kW + P_external_O2_prod

        # 1) Fresh fuel + steam conditioning from ambient boundary to SOFC state.
        fresh_external_hot = Stream(
            add_moles(fresh_fuel, {"H2O": steam_moles}),
            inp.T_SOFC_C, inp.P_sys_bar, "fresh_external_hot"
        )
        H_fresh_boundary = stream_enthalpy_kW(Stream(fresh_fuel, ambient_C, 1.0, "fuel_boundary_energy"))
        H_steam_boundary = stream_enthalpy_kW(Stream({"H2O": steam_moles}, ambient_C, 1.0, "steam_boundary_energy"))
        Q_feed_condition_kW = (
            stream_enthalpy_kW(fresh_external_hot)
            - H_fresh_boundary - H_steam_boundary - P_fuel_comp
        )

        # 2) Internal CO2 recycle sensible conditioning.  V1.0.3 did not model a
        # separate recycle compressor, so V1.0.5 preserves that core assumption.
        Q_CO2_recycle_condition_kW = 0.0
        if n_co2_recycle > EPS:
            recycle_cold = Stream({"CO2": n_co2_recycle}, inp.T_cond_C, 1.0, "CO2_recycle_cold")
            recycle_hot = Stream({"CO2": n_co2_recycle}, inp.T_SOFC_C, inp.P_sys_bar, "CO2_recycle_hot")
            Q_CO2_recycle_condition_kW = stream_enthalpy_kW(recycle_hot) - stream_enthalpy_kW(recycle_cold)

        # 3) Cathode-air compression + sensible conditioning.
        cathode_air_boundary_E = Stream(cath_in.moles, ambient_C, 1.0, "cathode_air_boundary_energy")
        Q_cathode_condition_kW = (
            stream_enthalpy_kW(cath_in) - stream_enthalpy_kW(cathode_air_boundary_E) - P_cath_comp
        )

        # 4) Pre-reformer duty already calculated independently.
        Q_prereformer_kW = float(preref_duty)

        # 5) Combined anode+cathode SOFC boundary. Oxygen ions are internal.
        Q_SOFC_kW = (
            stream_enthalpy_kW(anode_out) + stream_enthalpy_kW(cath_out)
            + P_stack_DC_kW
            - stream_enthalpy_kW(anode_in) - stream_enthalpy_kW(cath_in)
        )

        # 6) Inverter electrical loss becomes rejected heat.
        Q_inverter_kW = -max(0.0, P_stack_DC_kW - P_stack_AC_kW)

        # 7) OTM feed/sweep conditioning and upstream OMR reaction duty.
        Q_OTM_feed_condition_kW = 0.0
        Q_OTM_sweep_condition_kW = 0.0
        Q_OTM_reaction_kW = 0.0
        if otm_active and omr is not None and otm_feed is not None:
            if inp.OTM_feed_mode.upper() == "SOFC_CATHODE_EXHAUST":
                Q_OTM_feed_condition_kW = (
                    stream_enthalpy_kW(otm_feed) - stream_enthalpy_kW(cath_out) - P_otm_feed_comp
                )
            else:
                otm_air_boundary_E = Stream(otm_feed.moles, ambient_C, 1.0, "OTM_air_boundary_energy")
                Q_OTM_feed_condition_kW = (
                    stream_enthalpy_kW(otm_feed) - stream_enthalpy_kW(otm_air_boundary_E) - P_otm_feed_comp
                )
            otm_sweep_energy = Stream(dict(anode_purge.moles), inp.T_OTM_C, inp.P_OTM_sweep_bar, "OTM_sweep_energy")
            Q_OTM_sweep_condition_kW = stream_enthalpy_kW(otm_sweep_energy) - stream_enthalpy_kW(anode_purge)
            # Critical V1.0.5 ordering fix: read the OMR dictionary directly here.
            # This avoids the V1.0.4 omr_dh-before-assignment crash.
            Q_OTM_reaction_kW = float(omr.get("dH_kW", 0.0))

        # 8) C0/C1 external oxidant conditioning to burner state.
        Q_afterburner_oxidant_condition_kW = 0.0
        if config in {"C0", "C1"} and external_oxidant.n_mol_s > EPS:
            oxidant_hot = Stream(
                dict(external_oxidant.moles), inp.T_SOFC_C, max(anode_purge.P_bar, 1.0),
                "afterburner_oxidant_hot"
            )
            compressor_work = P_afterburner_air_comp if config == "C0" else 0.0
            Q_afterburner_oxidant_condition_kW = (
                stream_enthalpy_kW(oxidant_hot) - stream_enthalpy_kW(external_oxidant) - compressor_work
            )

        # 9) HP afterburner numerical enthalpy mismatch (nominally ~0 for adiabatic HP).
        Q_afterburner_kW = float(after_info.get("afterburner_enthalpy_change_kW", 0.0))

        # 10) Reduced-order isothermal vacuum work is rejected as heat.
        Q_vacuum_kW = -float(P_vac)

        # 11) Condenser sensible + latent heat rejection.
        Q_condenser_kW = (
            stream_enthalpy_kW(post_cond) + H_water - stream_enthalpy_kW(after_out)
        )

        # 12) CO2 compression/intercooling heat.
        Q_CO2_compression_kW = 0.0
        if captured_co2 > EPS and config != "C0":
            raw_co2 = Stream({"CO2": captured_co2}, inp.T_cond_C, 1.0, "captured_CO2_raw")
            Q_CO2_compression_kW = H_co2 - stream_enthalpy_kW(raw_co2) - P_co2_comp

        component_heat_ledger = {
            "feed_condition": Q_feed_condition_kW,
            "CO2_recycle_condition": Q_CO2_recycle_condition_kW,
            "cathode_condition": Q_cathode_condition_kW,
            "prereformer": Q_prereformer_kW,
            "SOFC": Q_SOFC_kW,
            "inverter": Q_inverter_kW,
            "OTM_feed_condition": Q_OTM_feed_condition_kW,
            "OTM_sweep_condition": Q_OTM_sweep_condition_kW,
            "OTM_reaction": Q_OTM_reaction_kW,
            "afterburner_oxidant_condition": Q_afterburner_oxidant_condition_kW,
            "afterburner": Q_afterburner_kW,
            "vacuum": Q_vacuum_kW,
            "condenser": Q_condenser_kW,
            "CO2_compression": Q_CO2_compression_kW,
        }
        Q_net_to_plant_kW = float(sum(component_heat_ledger.values()))
        Q_out_kW = max(0.0, -Q_net_to_plant_kW)

        # Genuine independent first-law residual.
        energy_residual = H_in + Q_net_to_plant_kW - H_out - P_net_core_kW
        energy_scale = max(abs(H_in), abs(H_out), abs(P_net_core_kW), abs(Q_net_to_plant_kW), 1.0)
        energy_err = abs(energy_residual) / energy_scale * 100.0

        # Screening CHP heat: satisfy internal process heat demand first, then
        # count only remaining recoverable heat as useful exported heat.
        recoverable_sources_kW = sum(max(0.0, -q) for q in [
            Q_SOFC_kW, Q_OTM_reaction_kW, Q_afterburner_kW, Q_condenser_kW
        ])
        process_heat_demands_kW = sum(max(0.0, q) for q in [
            Q_feed_condition_kW, Q_CO2_recycle_condition_kW, Q_cathode_condition_kW,
            Q_prereformer_kW, Q_OTM_feed_condition_kW, Q_OTM_sweep_condition_kW,
            Q_afterburner_oxidant_condition_kW
        ])
        recoverable_after_effectiveness_kW = inp.eps_HR * recoverable_sources_kW
        internal_heat_recovered_kW = min(process_heat_demands_kW, recoverable_after_effectiveness_kW)
        Q_useful = max(0.0, recoverable_after_effectiveness_kW - process_heat_demands_kW)
        heat_deficit = max(0.0, process_heat_demands_kW - recoverable_after_effectiveness_kW)

        # --------------------------------------------------------------
        # HEAT-DEFICIT PRIMARY-ENERGY PENALTY
        # No free external process heat.
        # Any remaining heat deficit is supplied using the workbook
        # External_heat_fuel_efficiency.
        # --------------------------------------------------------------
        external_heat_fuel_efficiency = data.econ_value(
            "External_heat_fuel_efficiency",
            default=0.90,
        )

        external_heat_fuel_efficiency = float(
            np.clip(external_heat_fuel_efficiency, 1.0e-6, 1.0)
        )

        external_heat_fuel_LHV_kW = (
            heat_deficit / external_heat_fuel_efficiency
        )

        total_primary_fuel_input_kW = (
            inp.Q_LHV_kW + external_heat_fuel_LHV_kW
        )
        # --------------------------------------------------------------
        # EXTERNAL-HEAT CO2 ACCOUNTING
        # Supplementary heat is assumed to use the same fuel as the case.
        # Its CO2 is outside the CCS train and is therefore uncaptured.
        # --------------------------------------------------------------

        external_heat_fuel_fraction = (
            external_heat_fuel_LHV_kW
            / max(inp.Q_LHV_kW, EPS)
        )

        external_heat_CO2_kg_s_gross = (
            fresh_carbon
            * species_mw_kg_per_mol("CO2")
            * external_heat_fuel_fraction
        )

        external_heat_CO2_kg_s_fossil = (
            external_heat_CO2_kg_s_gross
            * fossil_fraction
        )

        total_system_uncaptured_CO2_kg_s_gross = (
            uncaptured_co2_kg_s_gross
            + external_heat_CO2_kg_s_gross
        )

        total_system_uncaptured_CO2_kg_s_fossil = (
            uncaptured_co2_kg_s_fossil
            + external_heat_CO2_kg_s_fossil
        )

        specific_co2 = (
            total_system_uncaptured_CO2_kg_s_gross
            * 3600.0
            / max(P_net_kW, EPS)
            if P_net_kW > 0
            else float("inf")
        )

        specific_fossil_co2 = (
            total_system_uncaptured_CO2_kg_s_fossil
            * 3600.0
            / max(P_net_kW, EPS)
            if P_net_kW > 0
            else float("inf")
        )
        eta_el = (
            P_net_kW
            / max(total_primary_fuel_input_kW, EPS)
        )

        eta_chp = (
            P_net_kW + Q_useful
        ) / max(total_primary_fuel_input_kW, EPS)

        ex_factor = (
            1.04 if inp.fuel in {"Methane", "Biogas"}
            else 1.06
        )

        T_hot_K = max(
            after_out.T_C,
            inp.T_SOFC_C,
            inp.T_OTM_C if otm_active else inp.T_SOFC_C,
        ) + 273.15

        T0_K = ambient_C + 273.15

        Ex_heat = Q_useful * max(
            0.0,
            1.0 - T0_K / max(T_hot_K, T0_K + 1.0)
        )

        eta_ex = (
            P_net_kW + Ex_heat
        ) / max(
            ex_factor * total_primary_fuel_input_kW,
            EPS,
        )
        water_makeup_kg_s = steam_moles * species_mw_kg_per_mol("H2O")
        water_recovered_kg_s = mass_water
        net_water_kg_h = (water_makeup_kg_s - water_recovered_kg_s) * 3600.0

        # OTM KPIs.
        if omr is not None:
            o2_in_feed = otm_feed.moles.get("O2", 0.0)
            otm_recovery = omr["N_O2_mol_s"] / max(o2_in_feed, EPS)
            sweep_x = omr["sweep_out"].normalized()
            o2_sweep_frac = sweep_x.get("O2", 0.0)
            otm_area = omr["area_m2"]
            omr_conv = omr["conv"]
            omr_dh = omr["dH_kW"]
            omr_no2 = omr["N_O2_mol_s"]
            otm_solver = omr.get("area_solver_status", "")
        else:
            otm_recovery = float("nan")
            o2_sweep_frac = float("nan")
            otm_area = 0.0
            omr_conv = 1
            omr_dh = 0.0
            omr_no2 = 0.0
            otm_solver = "N/A"

        # ------------------------------------------------------------------
        # V1.0.5 FIX: shared physical feasibility gate
        # ------------------------------------------------------------------
        residual_combustion_demand = stoich_o2_demand_mol_s(after_out.moles)
        residual_combustible_fraction = normalized_residual_combustible_fraction(
            pre_oxidation_o2_demand, residual_combustion_demand
        )

        feasibility_probe = {
            "Configuration": config,
            "OTM_active": otm_active,
            "V_cell_V": vdat["V_cell_V"],
            "j_A_cm2": inp.j_A_cm2,
            "j_lim_A_cm2": ep.j_lim,
            "P_net_kW": P_net_kW,
            "Mass_balance_error_pct": mass_err,
            "Max_element_error_pct": max_elem_err,
            "Energy_balance_error_pct": energy_err,
            "aC_max": carbon["aC_max"],
            "Residual_combustible_fraction": residual_combustible_fraction,
            "CO2_capture_rate": ccr,
            "Dry_CO2_purity": dry_co2_purity,
            "OMR_conv": omr_conv,
        }
        feasibility_g, feasibility_failures = integrated_feasibility_constraints(feasibility_probe)
        phys = all(float(v) <= 0.0 for v in feasibility_g.values())

        result.update({
            "Status": "PASS" if phys else "INFEASIBLE",
            "Feasibility_failures": "; ".join(feasibility_failures),
            "Q_LHV_kW": inp.Q_LHV_kW,
            "LHV_MJ_kg": lhv,
            "Fuel_mdot_kg_s": mdot_fuel,
            "Fuel_ndot_mol_s": ndot_fuel,
            "Biogas_CH4_fraction": inp.biogas_ch4_fraction if inp.fuel == "Biogas" else np.nan,
            "T_SOFC_C": inp.T_SOFC_C,
            "P_sys_bar": inp.P_sys_bar,
            "S_C": inp.S_C,
            "U_f": inp.U_f,
            "j_A_cm2": inp.j_A_cm2,
            "j_lim_A_cm2": ep.j_lim,
            "U_O2_cath": inp.U_O2_cath,
            "f_preref": inp.f_preref,
            "r_AOGR": inp.r_AOGR,
            "r_CO2": inp.r_CO2,
            "AOGR_iterations": aogr_iters,
            "CO2_recycle_mol_s_internal": n_co2_recycle,
            "E_nernst_V": vdat["E_nernst_V"],
            "V_cell_V": vdat["V_cell_V"],
            "eta_act_an_V": vdat["eta_act_an_V"],
            "eta_act_cat_V": vdat["eta_act_cat_V"],
            "eta_ohmic_V": vdat["eta_ohmic_V"],
            "eta_conc_V": vdat["eta_conc_V"],
            "Stack_current_A": I_A,
            "Active_area_m2": active_area_cm2 / 1e4,
            "P_stack_DC_kW": P_stack_DC_kW,
            "P_stack_AC_kW": P_stack_AC_kW,
            "P_aux_kW": P_aux_kW,
            "P_cathode_compressor_kW": P_cath_comp,
            "P_fuel_compression_kW": P_fuel_comp,
            "P_OTM_feed_compression_kW": P_otm_feed_comp,
            "P_vacuum_kW": P_vac,
            "P_CO2_compression_kW": P_co2_comp,
            "P_afterburner_air_compression_kW": P_afterburner_air_comp,
            "P_external_O2_production_kW": P_external_O2_prod,
            "Cathode_compressor_backend": cath_comp_backend,
            "CO2_compressor_backend": co2_backend,
            "P_net_kW": P_net_kW,
            "P_net_core_kW": P_net_core_kW,
            "eta_el_net": eta_el,
            "Q_boundary_heat_out_kW": Q_out_kW,
            "Q_useful_kW": Q_useful,
            "Heat_deficit_kW": heat_deficit,
            "Internal_heat_recovered_kW": internal_heat_recovered_kW,
            "External_heat_fuel_efficiency": external_heat_fuel_efficiency,
            "External_heat_fuel_LHV_kW": external_heat_fuel_LHV_kW,
            "Total_primary_fuel_input_kW": total_primary_fuel_input_kW,
            "External_heat_CO2_kg_s_gross": external_heat_CO2_kg_s_gross,
            "External_heat_CO2_kg_s_fossil": external_heat_CO2_kg_s_fossil,
            "Total_system_uncaptured_CO2_kg_s_gross": total_system_uncaptured_CO2_kg_s_gross,
            "Total_system_uncaptured_CO2_kg_s_fossil": total_system_uncaptured_CO2_kg_s_fossil,
            "eta_CHP": eta_chp,
            "eta_exergy": eta_ex,
            "Prereformer_isothermal_dH_kW": preref_duty,
            "aC_methane_cracking": carbon["aC_methane_cracking"],
            "aC_boudouard": carbon["aC_boudouard"],
            "aC_CO_hydrogenation": carbon["aC_CO_hydrogenation"],
            "aC_max": carbon["aC_max"],
            "Carbon_safety_margin": carbon["carbon_safety_margin"],
            "Solid_carbon_diagnostic": carbon_solid,
            "T_afterburner_C": after_out.T_C,
            "Pre_oxidation_combustible_O2_demand_mol_s": pre_oxidation_o2_demand,
            "Residual_combustible_O2_demand_mol_s": residual_combustion_demand,
            "Residual_combustible_fraction": residual_combustible_fraction,
            "External_O2_mol_s": after_info.get("O2_external_mol_s", 0.0),
            "OTM_active": otm_active,
            "OTM_feed_mode": inp.OTM_feed_mode if otm_active else "N/A",
            "T_OTM_C": inp.T_OTM_C if otm_active else np.nan,
            "P_OTM_feed_bar": inp.P_OTM_feed_bar if otm_active else np.nan,
            "P_OTM_sweep_bar": inp.P_OTM_sweep_bar if otm_active else np.nan,
            "OTM_sigma_S_m": inp.sigma_S_m if otm_active else np.nan,
            "OTM_thickness_um": inp.membrane_thickness_um if otm_active else np.nan,
            "OTM_area_m2": otm_area,
            "OTM_O2_transfer_mol_s": omr_no2,
            "OTM_O2_recovery": otm_recovery,
            "OTM_sweep_out_O2_molfrac": o2_sweep_frac,
            "OTM_dH_kW": omr_dh,
            "OMR_conv": omr_conv,
            "OMR_area_solver": otm_solver,
            "Dry_CO2_purity": dry_co2_purity,
            "Captured_CO2_mol_s": captured_co2,
            "Captured_CO2_kg_s": co2_mdot,
            "CO2_capture_rate": ccr,
            "Uncaptured_CO2_kg_s_gross": uncaptured_co2_kg_s_gross,
            "Specific_CO2_kg_kWh_gross": specific_co2,
            "Specific_CO2_kg_kWh_fossil_scenario": specific_fossil_co2,
            "Condensed_water_kg_h": water_recovered_kg_s * 3600.0,
            "Net_water_consumption_kg_h": net_water_kg_h,
            "Condenser_Psat_water_bar": psat,
            "Mass_balance_error_pct": mass_err,
            "Element_C_error_pct": elem_errs["C"],
            "Element_H_error_pct": elem_errs["H"],
            "Element_O_error_pct": elem_errs["O"],
            "Element_N_error_pct": elem_errs["N"],
            "Max_element_error_pct": max_elem_err,
            "Energy_residual_kW": energy_residual,
            "Energy_balance_error_pct": energy_err,
            "Q_feed_condition_kW": Q_feed_condition_kW,
            "Q_CO2_recycle_condition_kW": Q_CO2_recycle_condition_kW,
            "Q_cathode_condition_kW": Q_cathode_condition_kW,
            "Q_prereformer_kW": Q_prereformer_kW,
            "Q_SOFC_kW": Q_SOFC_kW,
            "Q_inverter_kW": Q_inverter_kW,
            "Q_OTM_feed_condition_kW": Q_OTM_feed_condition_kW,
            "Q_OTM_sweep_condition_kW": Q_OTM_sweep_condition_kW,
            "Q_OTM_reaction_kW": Q_OTM_reaction_kW,
            "Q_afterburner_oxidant_condition_kW": Q_afterburner_oxidant_condition_kW,
            "Q_afterburner_kW": Q_afterburner_kW,
            "Q_vacuum_kW": Q_vacuum_kW,
            "Q_condenser_kW": Q_condenser_kW,
            "Q_CO2_compression_heat_kW": Q_CO2_compression_kW,
            "Q_recoverable_sources_kW": recoverable_sources_kW,
            "Q_process_heat_demands_kW": process_heat_demands_kW,
            "Q_internal_recovered_kW": internal_heat_recovered_kW,
            "Runtime_s": time.time() - t0,
        })

        if return_streams:
            result["_streams"] = streams_for_debug
        return result

    except Exception as e:
        result.update({
            "Status": "ERROR",
            "Failure": f"{type(e).__name__}: {e}",
            "Runtime_s": time.time() - t0,
        })
        if return_streams:
            result["_streams"] = streams_for_debug
        return result


# -----------------------------------------------------------------------------
# ECONOMIC SCREENING / LCOE / CO2 AVOIDANCE COST
# -----------------------------------------------------------------------------


def capital_recovery_factor(rate: float, years: float) -> float:
    if years <= 0:
        return 1.0
    if abs(rate) < 1e-12:
        return 1.0 / years
    return rate * (1 + rate) ** years / ((1 + rate) ** years - 1)


def fuel_price_parameter(fuel: str) -> str:
    return {"Methane": "Methane_Price", "Biogas": "Biogas_Price", "Propane": "Propane_Price"}[fuel]


def economic_assessment(data: WorkbookData, res: Mapping[str, Any], overrides: Optional[Mapping[str, float]] = None) -> Dict[str, float]:
    o = dict(overrides or {})
    if res.get("Status") not in {"PASS", "INFEASIBLE"} or not finite(res.get("P_net_kW", np.nan)) or res.get("P_net_kW", 0) <= 0:
        return {
            "Heat_exchanger_duty_basis_kW": float("nan"),
            "Heat_exchanger_CAPEX_USD": float("inf"),
            "CAPEX_USD": float("inf"),
            "Annual_cost_USD_y": float("inf"),
            "LCOE_USD_kWh": float("inf"),
            "Annual_emissions_tCO2_y": float("inf"),
            "Annual_captured_tCO2_y": 0.0,
        }

    P_stack = max(0.0, float(res["P_stack_DC_kW"]))
    P_net = max(EPS, float(res["P_net_kW"]))
    Qfuel_base = float(
        res["Q_LHV_kW"]
    )

    Qfuel_total = float(
        res.get(
            "Total_primary_fuel_input_kW",
            Qfuel_base,
        )
    )
    area = max(0.0, float(res.get("OTM_area_m2", 0.0)))
    aux = max(0.0, float(res.get("P_aux_kW", 0.0)))
    captured_kg_s = max(0.0, float(res.get("Captured_CO2_kg_s", 0.0)))

    # --------------------------------------------------------------
    # AREA-AWARE SOFC STACK CAPEX
    #
    # Power-based and area-based stack costs are ALTERNATIVE total
    # stack-cost estimates. Use the larger one to avoid double counting
    # while preventing low-j / huge-area designs from becoming free.
    # --------------------------------------------------------------

    stack_capex_per_kW = float(
        o.get(
            "stack_CAPEX",
            data.econ_value("Stack_CAPEX", default=1200),
        )
    )

    active_area_m2 = max(
        0.0,
        float(res.get("Active_area_m2", 0.0)),
    )

    stack_area_capex_per_m2 = data.econ_value(
        "Active_Area_CAPEX_reference",
        default=float("nan"),
    )

    stack_capex_power_basis = (
        stack_capex_per_kW * P_stack
    )

    if (
        finite(stack_area_capex_per_m2)
        and stack_area_capex_per_m2 > 0.0
    ):

        stack_capex_area_basis = (
            stack_area_capex_per_m2
            * active_area_m2
        )

        # IMPORTANT:
        # Do NOT add power + area costs.
        # They are alternative estimates of total stack cost.
        stack_capex = max(
            stack_capex_power_basis,
            stack_capex_area_basis,
        )

    else:

        stack_capex_area_basis = float("nan")
        stack_capex = stack_capex_power_basis
    reformer = data.econ_value("Reformer_CAPEX", default=450) * Qfuel_base
    bop = data.econ_value("BOP_CAPEX", default=300) * P_stack
    inverter = data.econ_value("DC_AC_inverter_CAPEX", default=110) * P_stack
    heat_exchanger_duty_basis_kW = (
        max(
            0.0,
            float(res.get("Internal_heat_recovered_kW", 0.0)),
        )
        +
        max(
            0.0,
            float(res.get("Q_useful_kW", 0.0)),
        )
    )

    heat_hex = (
        data.econ_value(
            "Heat_exchanger_CAPEX",
            default=150,
        )
        * heat_exchanger_duty_basis_kW
    )
    condenser = data.econ_value("Condenser_CAPEX", default=110) * max(0.0, float(res.get("Q_boundary_heat_out_kW", 0.0)))
    otm_mem = data.otm_econ_value("OTM_membrane_cost", default=400) * area
    otm_installed_mult = data.otm_econ_value("Installed_cost_multiplier", default=1.34)
    otm_cost = otm_mem * otm_installed_mult
    comp_capex = data.otm_econ_value("Compressor_CAPEX", default=200) * aux

    direct = stack_capex + reformer + bop + inverter + heat_hex + condenser + otm_cost + comp_capex
    install = data.econ_value("Installation_EPC_fraction", default=0.25)
    contingency = data.econ_value("Contingency_fraction", default=0.10)
    capex = direct * (1.0 + install + contingency)

    rate = float(o.get("discount_rate", data.econ_value("Discount_Rate", default=0.08)))
    life = data.econ_value("Project_Life", default=25)
    cf = float(o.get("capacity_factor", data.econ_value("Capacity_Factor", default=0.85)))
    annual_h = 8760.0 * cf
    annual_energy = P_net * annual_h
    crf = capital_recovery_factor(rate, life)
    annualized_capex = capex * crf

    fixed_om_pct = data.econ_value("Fixed_OM_pct_CAPEX_y", default=3.5) / 100.0
    fixed_om = capex * fixed_om_pct
    var_om = data.econ_value("Variable_OM_USD_MWh", default=5.0) * annual_energy / 1000.0
    fuel_price = float(o.get("fuel_price_USD_GJ", data.econ_value(fuel_price_parameter(str(res["Fuel"])), default=10.0)))
    fuel_GJ_y = Qfuel_total * annual_h * 0.0036
    fuel_cost = fuel_GJ_y * fuel_price
    water_m3_y = max(0.0, float(res.get("Net_water_consumption_kg_h", 0.0))) / 1000.0 * annual_h
    water_cost = water_m3_y * data.econ_value("Process_water_USD_m3", default=0.8)
    captured_t_y = captured_kg_s * 3.6 * annual_h  # kg/s *3600 h /1000
    ts_cost = captured_t_y * data.econ_value("CO2_transport_storage_cost", default=15.0)

    annual_cost = annualized_capex + fixed_om + var_om + fuel_cost + water_cost + ts_cost
    lcoe = annual_cost / max(annual_energy, EPS)
    annual_emissions = max(
        0.0,
        float(
            res.get(
                "Total_system_uncaptured_CO2_kg_s_gross",
                res.get("Uncaptured_CO2_kg_s_gross", 0.0),
                )
        ),
    ) * 3.6 * annual_h
    return {
        "CAPEX_USD": capex,
        "Annualized_CAPEX_USD_y": annualized_capex,
        "Annual_fixed_OM_USD_y": fixed_om,
        "Annual_variable_OM_USD_y": var_om,
        "Annual_fuel_cost_USD_y": fuel_cost,
        "Annual_water_cost_USD_y": water_cost,
        "Annual_CO2_transport_storage_USD_y": ts_cost,
        "Annual_cost_USD_y": annual_cost,
        "Annual_energy_kWh_y": annual_energy,
        "LCOE_USD_kWh": lcoe,
        "Annual_emissions_tCO2_y": annual_emissions,
        "Annual_captured_tCO2_y": captured_t_y,
    }


def avoidance_cost_annual_basis(
    capture_econ: Mapping[str, float],
    ref_econ: Mapping[str, float],
) -> float:
    """
    Legacy annual-cost / annual-emissions CCA.
    Retained for audit only.
    """

    avoided = (
        float(ref_econ["Annual_emissions_tCO2_y"])
        - float(capture_econ["Annual_emissions_tCO2_y"])
    )

    if avoided <= 1.0e-9:
        return float("inf")

    return (
        float(capture_econ["Annual_cost_USD_y"])
        - float(ref_econ["Annual_cost_USD_y"])
    ) / avoided


def avoidance_cost(
    capture_econ: Mapping[str, float],
    ref_econ: Mapping[str, float],
) -> float:
    """
    Electricity-normalized CO2 avoidance cost.

    Formal NSGA-II CCA objective.

    CCA =
        (LCOE_capture - LCOE_reference)
        /
        (CO2_intensity_reference - CO2_intensity_capture)

    Units:
        (USD/kWh) / (tCO2/kWh) = USD/tCO2
    """

    cap_energy = float(
        capture_econ.get("Annual_energy_kWh_y", 0.0)
    )

    ref_energy = float(
        ref_econ.get("Annual_energy_kWh_y", 0.0)
    )

    if cap_energy <= EPS or ref_energy <= EPS:
        return float("inf")

    cap_emission_intensity = (
        float(capture_econ["Annual_emissions_tCO2_y"])
        / cap_energy
    )

    ref_emission_intensity = (
        float(ref_econ["Annual_emissions_tCO2_y"])
        / ref_energy
    )

    avoided_emission_intensity = (
        ref_emission_intensity
        - cap_emission_intensity
    )

    if avoided_emission_intensity <= 1.0e-15:
        return float("inf")

    lcoe_difference = (
        float(capture_econ["LCOE_USD_kWh"])
        - float(ref_econ["LCOE_USD_kWh"])
    )

    return (
        lcoe_difference
        / avoided_emission_intensity
    )


# -----------------------------------------------------------------------------
# COMPONENT VALIDATION
# -----------------------------------------------------------------------------


def validate_reforming(data: WorkbookData, mode: ModeSettings, outdir: Path, logger: logging.Logger) -> Tuple[Any, Any]:
    mapping = {
        "Methane": "03_Methane_Reforming",
        "Biogas": "04_Biogas_Reforming",
        "Propane": "05_Propane_Reforming",
    }
    detail_rows = []
    summary_rows = []
    species = ["H2", "CO", "CO2", "CH4", "C3H8", "C2H4"]
    for fuel, sheet in mapping.items():
        df = data.sheets[sheet].copy().dropna(subset=["Temperature_C", "Pressure_bar", "S_C"])
        if mode.reform_rows_per_fuel < len(df):
            idx = np.linspace(0, len(df)-1, mode.reform_rows_per_fuel).astype(int)
            df = df.iloc[idx]
        y_true, y_pred = [], []
        for _, row in df.iterrows():
            xch4 = float(row["Biogas_CH4_Fraction"]) if fuel == "Biogas" and not pd.isna(row["Biogas_CH4_Fraction"]) else 0.6
            pred = reforming_equilibrium_basis(fuel, float(row["Temperature_C"]), float(row["Pressure_bar"]), float(row["S_C"]), xch4)
            for sp in species:
                col = f"{sp}_dry_molpct"
                if col in df.columns and not pd.isna(row.get(col)):
                    yt = float(row[col])
                    yp = float(pred[sp])
                    y_true.append(yt); y_pred.append(yp)
                    detail_rows.append({
                        "Fuel": fuel, "Dataset_ID": row.get("Dataset_ID"), "Species": sp,
                        "Observed_molpct": yt, "Predicted_molpct": yp,
                        "Temperature_C": row["Temperature_C"], "Pressure_bar": row["Pressure_bar"], "S_C": row["S_C"],
                        "Evidence_Class": row.get("Data_Status", "MODEL_DEVELOPMENT_REFERENCE"),
                    })
        # Major-species MAPE: exclude trace values below 0.5 mol% from the
        # percentage denominator. Trace-species accuracy remains represented by
        # the all-point R2/RMSE/MAE metrics.
        m = metrics_regression(y_true, y_pred, mape_min_abs=0.5)
        m.update({
            "Subsystem": "Reforming", "Fuel": fuel,
            "Acceptance_R2": 0.975, "Acceptance_MAPE_pct": 10.0,
            "MAPE_Min_Observed_molpct": 0.5,
        })
        m["Pass_Internal_QA"] = bool(m["R2"] >= 0.975 and m["MAPE_pct"] <= 10.0)
        summary_rows.append(m)
        logger.info("Reforming %-7s internal QA | R2=%.5f MAPE=%.2f%% | %s", fuel, m["R2"], m["MAPE_pct"], "PASS" if m["Pass_Internal_QA"] else "REVIEW")
    return pd.DataFrame(detail_rows), pd.DataFrame(summary_rows)


def validate_coking(data: WorkbookData, mode: ModeSettings, logger: logging.Logger) -> Tuple[Any, Any]:
    df = data.sheets["06_Coking_Data"].copy().dropna(subset=["Fuel", "Temperature_C", "Pressure_bar", "S_C", "Carbon_Detected"])
    if mode.coking_rows < len(df):
        idx = np.linspace(0, len(df)-1, mode.coking_rows).astype(int)
        df = df.iloc[idx].copy()
    rows = []
    for _, row in df.iterrows():
        fuel = str(row["Fuel"])
        xch4 = float(row["Biogas_CH4_Fraction"]) if fuel == "Biogas" and not pd.isna(row["Biogas_CH4_Fraction"]) else 0.6
        fuel_m = fresh_fuel_moles(fuel, 1.0, xch4)
        steam = {"H2O": float(row["S_C"]) * hydrocarbon_carbon_mol_s(fuel, 1.0, xch4)}
        s = Stream(add_moles(fuel_m, steam), float(row["Temperature_C"]), float(row["Pressure_bar"]), "coking_QA")
        ac = carbon_activity(s)
        try:
            csolid = equilibrium_solid_carbon_mol(s)
        except Exception:
            csolid = float("nan")
        pred_yes = ac["aC_max"] >= 1.0 or (finite(csolid) and csolid > 1e-9)
        obs_yes = str(row["Carbon_Detected"]).strip().upper() == "YES"
        rows.append({
            "Dataset_ID": row.get("Dataset_ID"), "Fuel": fuel,
            "Observed_Carbon": obs_yes, "Predicted_Carbon": pred_yes,
            "aC_max": ac["aC_max"], "Solid_C_diagnostic": csolid,
            "Temperature_C": row["Temperature_C"], "Pressure_bar": row["Pressure_bar"], "S_C": row["S_C"],
            "Evidence_Class": row.get("Data_Status"),
        })
    detail = pd.DataFrame(rows)
    if len(detail):
        accuracy = float(np.mean(detail["Observed_Carbon"] == detail["Predicted_Carbon"]))
        positives = detail[detail["Observed_Carbon"] == True]
        fn = int(np.sum((positives["Predicted_Carbon"] == False))) if len(positives) else 0
        fnr = fn / max(len(positives), 1)
    else:
        accuracy, fnr = float("nan"), float("nan")
    summary = pd.DataFrame([{
        "Subsystem": "Carbon risk", "N": len(detail), "Accuracy": accuracy,
        "False_Negative_Rate": fnr, "Target_Accuracy": 0.95,
        "Pass_Internal_QA": bool(accuracy >= 0.95 and fnr <= 0.02),
        "Evidence_Class": "MODEL_DEVELOPMENT_REFERENCE",
    }])
    logger.info("Coking internal QA | accuracy=%.4f FNR=%.4f | %s", accuracy, fnr, "PASS" if summary.iloc[0]["Pass_Internal_QA"] else "REVIEW")
    return detail, summary


def mlmin_to_molmin(flow_ml_min: float, T_C: float, P_bar: float) -> float:
    V_m3_min = flow_ml_min * 1e-6
    return P_bar * 1e5 * V_m3_min / (R_J_MOL_K * (T_C + 273.15))


def otm_case_streams(row: Mapping[str, Any]) -> Tuple[Stream, Stream, List[str]]:
    notes: List[str] = []
    T = float(row["T_C"])
    Pf = float(row["Feed_P_bar"])
    Ps = float(row["Sweep_P_bar"])
    Tflow = float(row["Flow_Reference_T_C"])

    f_low, f_high = row.get("Feed_Flow_mL_min_Low"), row.get("Feed_Flow_mL_min_High")
    if pd.isna(f_low) and pd.isna(f_high):
        feed_ml = 300.0
        notes.append("Feed flow absent in V8 validation row; 300 mL/min scientific runtime assumption used for convergence check only.")
    else:
        vals = [float(v) for v in [f_low, f_high] if not pd.isna(v)]
        feed_ml = float(np.mean(vals))
    s_low, s_high = row.get("Sweep_Flow_mL_min_Low"), row.get("Sweep_Flow_mL_min_High")
    vals = [float(v) for v in [s_low, s_high] if not pd.isna(v)]
    sweep_ml = float(np.mean(vals)) if vals else 40.0

    feed_key = str(row["Feed_Key_Species"])
    feed_frac = np.mean([float(v) for v in [row["Feed_Key_Species_molpct_Low"], row["Feed_Key_Species_molpct_High"]] if not pd.isna(v)]) / 100.0
    if feed_key == "O2":
        feed_comp = {"O2": feed_frac, "N2": 1.0-feed_frac}
    elif feed_key == "H2O":
        feed_comp = {"H2O": feed_frac, "AR": 1.0-feed_frac}
    else:
        feed_comp = {feed_key: feed_frac, "AR": 1.0-feed_frac}

    sweep_key = str(row["Sweep_Key_Species"])
    sweep_frac = np.mean([float(v) for v in [row["Sweep_Key_Species_molpct_Low"], row["Sweep_Key_Species_molpct_High"]] if not pd.isna(v)]) / 100.0
    if sweep_frac >= 0.999999:
        sweep_comp = {sweep_key: 1.0}
    else:
        sweep_comp = {sweep_key: sweep_frac, "AR": 1.0-sweep_frac}

    nf = mlmin_to_molmin(feed_ml, Tflow, Pf) / 60.0
    ns = mlmin_to_molmin(sweep_ml, Tflow, Ps) / 60.0
    return Stream(scale_moles(feed_comp, nf), T, Pf, "OTM_validation_feed"), Stream(scale_moles(sweep_comp, ns), T, Ps, "OTM_validation_sweep"), notes


def omr_atom_closure(feed_in: Stream, sweep_in: Stream, feed_out: Stream, sweep_out: Stream) -> float:
    ain = element_totals(add_moles(feed_in.moles, sweep_in.moles))
    aout = element_totals(add_moles(feed_out.moles, sweep_out.moles))
    errs = []
    for e in ain:
        if ain[e] > EPS:
            errs.append(abs(ain[e] - aout[e]) / ain[e] * 100.0)
    return max(errs) if errs else 0.0


def validate_otm_standalone(data: WorkbookData, logger: logging.Logger) -> Tuple[Any, Any]:
    df = data.sheets["24_OTM_Validation_Cases"].dropna(subset=["Case_ID"]).copy()
    mat_df = data.sheets["23_OTM_Materials"].dropna(subset=["Material_ID"]).copy()
    mats = {str(r["Material_ID"]): r for _, r in mat_df.iterrows()}
    rows = []
    for _, row in df.iterrows():
        feed, sweep, notes = otm_case_streams(row)
        mid = str(row["Material_ID"])
        mat = mats[mid]
        sigma = float(row["Sigma_Fit_S_m"])
        L = float(row["Thickness_um"])
        Lc = float(mat.get("Characteristic_Length_um", 0.0) if not pd.isna(mat.get("Characteristic_Length_um", np.nan)) else 0.0)
        A = float(row["Membrane_Area_cm2"]) / 1e4
        try:
            r = omr_call(float(row["T_C"]), feed, sweep, A, sigma, L, Lc, float(row["Feed_P_bar"]), float(row["Sweep_P_bar"]))
            closure = omr_atom_closure(feed, sweep, r["feed_out"], r["sweep_out"])
            flux = r["N_O2_mol_s"] / max(A, EPS)
            status = "PASS" if r["conv"] == 1 and r["N_O2_mol_s"] >= 0 and closure <= 0.10 else "FAIL"
            rows.append({
                "Case_ID": row["Case_ID"], "Material_ID": mid, "Concept": row["Concept"],
                "T_C": row["T_C"], "Area_m2": A, "Sigma_S_m": sigma, "Thickness_um": L,
                "O2_transfer_mol_s": r["N_O2_mol_s"], "Flux_mol_m2_s": flux,
                "pO2_feed_Pa": r["pO2_feed_Pa"], "pO2_sweep_Pa": r["pO2_sweep_Pa"],
                "dH_kW": r["dH_kW"], "OMR_conv": r["conv"], "Max_element_closure_pct": closure,
                "Status": status, "Evidence_Class": row["Data_Class"], "Notes": " | ".join(notes),
            })
        except Exception as e:
            rows.append({"Case_ID": row["Case_ID"], "Material_ID": mid, "Status": "ERROR", "Failure": f"{type(e).__name__}: {e}", "Evidence_Class": row["Data_Class"], "Notes": " | ".join(notes)})
    detail = pd.DataFrame(rows)
    passed = int(np.sum(detail["Status"] == "PASS")) if len(detail) else 0
    summary = pd.DataFrame([{
        "Subsystem": "OTM upstream OMR", "Cases": len(detail), "Passed": passed,
        "Pass_Fraction": passed/max(len(detail),1), "Hard_Gate": "conv=1 + nonnegative transfer + elemental closure <=0.10%",
        "Pass": passed == len(detail), "Evidence_Class": "LITERATURE_REPORTED",
    }])
    logger.info("OTM standalone validation | %d/%d PASS", passed, len(detail))
    return detail, summary


# -----------------------------------------------------------------------------
# BASELINE C0-C4 + DESIGN SWEEP
# -----------------------------------------------------------------------------


def baseline_cases_from_workbook(data: WorkbookData) -> Any:
    return data.sheets["47_0D_Baseline_Cases"].dropna(subset=["Case_ID"]).copy()


def system_inputs_from_baseline_row(data: WorkbookData, row: Mapping[str, Any]) -> SystemInputs:
    overrides = {
        "Q_LHV_kW": float(row["Q_LHV_kW"]),
        "T_SOFC_C": float(row["T_SOFC_C"]),
        "P_sys_bar": float(row["P_sys_bar"]),
        "S_C": float(row["S_C"]),
        "U_f": float(row["U_f"]),
        "j_A_cm2": float(row["j_A_cm2"]),
        "U_O2_cath": float(row["U_O2_cath"]),
        "f_preref": float(row["f_preref"]),
        "r_AOGR": float(row["r_AOGR"]),
        "r_CO2": float(row["r_CO2"]),
        "OTM_feed_mode": str(row["OTM_Feed_Mode"]),
    }
    if not pd.isna(row.get("T_OTM_C", np.nan)):
        overrides["T_OTM_C"] = float(row["T_OTM_C"])
    return default_system_inputs(data, str(row["Fuel"]), str(row["Configuration"]), overrides)


def run_baseline_matrix(data: WorkbookData, echem: ElectrochemParams, logger: logging.Logger) -> Any:
    cases = baseline_cases_from_workbook(data)
    results = []
    for i, row in cases.iterrows():
        inp = system_inputs_from_baseline_row(data, row)
        logger.info("Baseline %s | %s | %s", row["Case_ID"], inp.fuel, inp.configuration)
        r = simulate_integrated_case(data, inp, echem)
        r["Case_ID"] = row["Case_ID"]
        econ = economic_assessment(data, r)
        r.update(econ)
        results.append(r)
        logger.info("  -> %-10s eta=%.3f Pnet=%.2f kW aC=%.3g OTM_A=%.3g m2 CCR=%.3f",
                    r.get("Status"), safe_float(r.get("eta_el_net")), safe_float(r.get("P_net_kW")),
                    safe_float(r.get("aC_max")), safe_float(r.get("OTM_area_m2")), safe_float(r.get("CO2_capture_rate")))
        if r.get("Status") == "INFEASIBLE":
            logger.info("     infeasibility: %s", r.get("Feasibility_failures", "unspecified"))
        if r.get("Status") == "ERROR":
            failure = str(r.get("Failure", "unknown baseline failure"))
            logger.error("  -> BASELINE ROOT FAILURE: %s", failure)
            raise RuntimeError(
                f"Baseline {row['Case_ID']} ({inp.fuel}/{inp.configuration}) failed: {failure}. "
                "The run is stopped before design sweep/optimization so the first physics/data error is not hidden."
            )
    return pd.DataFrame(results)
def run_common_active_area_check(
    data: WorkbookData,
    echem: ElectrochemParams,
    baseline: Any,
    logger: logging.Logger,
) -> Tuple[Any, float]:
    """
    Additional common-total-SOFC-active-area sensitivity.

    The normal study remains the equal-LHV/common-operating-framework
    comparison.

    This sensitivity takes the total SOFC active area of the Methane/C0
    baseline as a common reference and re-runs all workbook baseline
    configurations using that same total stack active area.

    No SOFC, Cantera, OMR, CCS, heat-balance, or economic equations
    are changed.
    """

    # ----------------------------------------------------------
    # 1. Find the reference Methane/C0 baseline
    # ----------------------------------------------------------

    source = baseline[
        (
            baseline["Fuel"].astype(str)
            == COMMON_AREA_SOURCE_FUEL
        )
        &
        (
            baseline["Configuration"].astype(str)
            == COMMON_AREA_SOURCE_CONFIG
        )
    ]

    if len(source) != 1:
        raise RuntimeError(
            "Common-area sensitivity could not identify exactly one "
            "Methane/C0 baseline case."
        )

    common_area_m2 = float(
        source.iloc[0]["Active_area_m2"]
    )

    if not finite(common_area_m2) or common_area_m2 <= 0.0:
        raise RuntimeError(
            "Common-area sensitivity obtained an invalid reference area."
        )

    logger.info(
        "Common total SOFC active-area sensitivity | "
        "reference=%s/%s | area=%.8f m2",
        COMMON_AREA_SOURCE_FUEL,
        COMMON_AREA_SOURCE_CONFIG,
        common_area_m2,
    )

    # ----------------------------------------------------------
    # 2. Read the same 18 baseline cases from the workbook
    # ----------------------------------------------------------

    cases = baseline_cases_from_workbook(data)

    rows = []

    for _, wbrow in cases.iterrows():

        case_id = str(wbrow["Case_ID"])
        fuel = str(wbrow["Fuel"])
        config = str(wbrow["Configuration"])

        # ------------------------------------------------------
        # Find original baseline result
        # ------------------------------------------------------

        original_match = baseline[
            baseline["Case_ID"].astype(str)
            == case_id
        ]

        if len(original_match) != 1:
            raise RuntimeError(
                f"Common-area sensitivity could not find baseline "
                f"Case_ID={case_id}."
            )

        original = original_match.iloc[0]

        # ------------------------------------------------------
        # Stack current from the original equal-LHV baseline
        # ------------------------------------------------------

        stack_current_A = float(
            original["Stack_current_A"]
        )

        # ------------------------------------------------------
        # Calculate current density required to obtain the
        # SAME total stack active area:
        #
        #       j = I / A
        #
        # A is converted from m2 to cm2.
        # ------------------------------------------------------

        j_fixed_A_cm2 = (
            stack_current_A
            /
            (common_area_m2 * 1.0e4)
        )

        # ------------------------------------------------------
        # Rebuild original baseline input
        # ------------------------------------------------------

        original_input = system_inputs_from_baseline_row(
            data,
            wbrow,
        )

        # ------------------------------------------------------
        # Change ONLY current density so total area becomes
        # equal to the common reference area.
        # ------------------------------------------------------

        fixed_input = dataclasses.replace(
            original_input,
            j_A_cm2=float(j_fixed_A_cm2),
        )

        # ------------------------------------------------------
        # Re-run the normal validated integrated model
        # ------------------------------------------------------

        fixed = simulate_integrated_case(
            data,
            fixed_input,
            echem,
        )

        fixed_econ = economic_assessment(
            data,
            fixed,
        )

        fixed_area_m2 = safe_float(
            fixed.get("Active_area_m2"),
            float("nan"),
        )

        # ------------------------------------------------------
        # Check how closely the resulting area matches target
        # ------------------------------------------------------

        if finite(fixed_area_m2):
            relative_area_error = (
                abs(
                    fixed_area_m2
                    - common_area_m2
                )
                /
                common_area_m2
            )
        else:
            relative_area_error = float("inf")

        area_target_pass = bool(
            relative_area_error
            <= COMMON_AREA_REL_TOL
        )

        overall_pass = bool(
            fixed.get("Status") == "PASS"
            and area_target_pass
        )

        # ------------------------------------------------------
        # Save both original and fixed-area values
        # ------------------------------------------------------

        rows.append({
            "Case_ID":
                case_id,

            "Fuel":
                fuel,

            "Configuration":
                config,

            "Comparison_Type":
                "COMMON_TOTAL_SOFC_ACTIVE_AREA_SENSITIVITY",

            "Common_area_reference":
                f"{COMMON_AREA_SOURCE_FUEL}/{COMMON_AREA_SOURCE_CONFIG}",

            "Common_area_target_m2":
                common_area_m2,

            "Original_j_A_cm2":
                original.get("j_A_cm2"),

            "Fixed_area_j_A_cm2":
                j_fixed_A_cm2,

            "Original_Active_area_m2":
                original.get("Active_area_m2"),

            "Fixed_Active_area_m2":
                fixed_area_m2,

            "Relative_area_error":
                relative_area_error,

            "Area_target_PASS":
                area_target_pass,

            "Original_Status":
                original.get("Status"),

            "Fixed_area_Status":
                fixed.get("Status"),

            "Overall_PASS":
                overall_pass,

            "Original_eta_el_net":
                original.get("eta_el_net"),

            "Fixed_eta_el_net":
                fixed.get("eta_el_net"),

            "Original_P_net_kW":
                original.get("P_net_kW"),

            "Fixed_P_net_kW":
                fixed.get("P_net_kW"),

            "Fixed_V_cell_V":
                fixed.get("V_cell_V"),

            "Fixed_aC_max":
                fixed.get("aC_max"),

            "Fixed_OTM_area_m2":
                fixed.get("OTM_area_m2"),

            "Fixed_CO2_capture_rate":
                fixed.get("CO2_capture_rate"),

            "Fixed_Dry_CO2_purity":
                fixed.get("Dry_CO2_purity"),

            "Fixed_LCOE_USD_kWh":
                fixed_econ.get("LCOE_USD_kWh"),
        })

    out = pd.DataFrame(rows)

    logger.info(
        "Common total active-area sensitivity | PASS=%d/%d",
        int(out["Overall_PASS"].sum()),
        len(out),
    )

    return out, common_area_m2

def design_inputs_from_row(data: WorkbookData, row: Mapping[str, Any]) -> SystemInputs:
    # Design sheet lacks pre-reforming/recycle/OTM operating variables; use V8 base
    # for those and run C2 as the broad integrated design-space screen.
    overrides = {
        "Q_LHV_kW": float(row["Thermal_Input_kW_LHV"]),
        "T_SOFC_C": float(row["Temperature_C"]),
        "P_sys_bar": float(row["Pressure_bar"]),
        "S_C": float(row["S_C"]),
        "U_f": float(row["Fuel_Utilization"]),
        "j_A_cm2": float(row["Current_Density_A_cm2"]),
        "U_O2_cath": float(row["Cathode_Air_Utilization"]),
        "lambda_excess": float(row["Oxy_Combustor_Excess_O2"]),
        "T_cond_C": float(row["Condenser_T_C"]),
        "P_CO2_final_bar": float(row["CO2_Final_Pressure_bar"]),
        "biogas_ch4_fraction": float(row["Biogas_CH4_Fraction"]) if str(row["Fuel"]) == "Biogas" else 0.6,
        "r_AOGR": 0.0, "r_CO2": 0.0,
    }
    return default_system_inputs(data, str(row["Fuel"]), "C2", overrides)


def run_design_sweep(data: WorkbookData, echem: ElectrochemParams, mode: ModeSettings, logger: logging.Logger) -> Any:
    df = data.sheets["11_Simulation_Design"].dropna(subset=["Case_ID"]).copy().iloc[:mode.design_rows]
    results = []
    for k, (_, row) in enumerate(df.iterrows(), start=1):
        inp = design_inputs_from_row(data, row)
        r = simulate_integrated_case(data, inp, echem)
        r["Case_ID"] = row["Case_ID"]
        r["Run_Group"] = row.get("Run_Group")
        results.append(r)
        if r.get("Status") == "ERROR":
            logger.error("Design case %s ERROR: %s", row.get("Case_ID"), r.get("Failure", "unknown"))
        if k == 1 or k % mode.save_every_design == 0 or k == len(df):
            logger.info(
                "Design sweep progress %d/%d | feasible=%d | errors=%d",
                k, len(df),
                sum(x.get("Status") == "PASS" for x in results),
                sum(x.get("Status") == "ERROR" for x in results),
            )
    out = pd.DataFrame(results)
    if len(out) and np.all(out["Status"].astype(str) == "ERROR"):
        first = out.iloc[0].get("Failure", "unknown")
        raise RuntimeError(f"All design-sweep cases failed. First failure: {first}")
    return out


# -----------------------------------------------------------------------------
# NSGA-II C4 OPTIMIZATION
# -----------------------------------------------------------------------------

OPT_NAMES = [
    "T_SOFC_C", "P_sys_bar", "j_A_cm2", "U_f", "S_C",
    "T_OTM_C", "P_OTM_feed_bar", "P_OTM_sweep_bar",
    "lambda_excess", "r_AOGR", "r_CO2",
]


def optimization_bounds(data: WorkbookData) -> Tuple[np.ndarray, np.ndarray]:
    b = data.sheets["17_Optimization_Bounds"].dropna(subset=["Variable"]).copy()
    by_symbol = {str(r["Symbol"]): r for _, r in b.iterrows()}
    symbol_map = {
        "T_SOFC_C": "T_SOFC", "P_sys_bar": "P_sys", "j_A_cm2": "j", "U_f": "U_f", "S_C": "S/C",
        "T_OTM_C": "T_OTM", "P_OTM_feed_bar": "P_OTM,feed", "P_OTM_sweep_bar": "P_OTM,sweep",
        "lambda_excess": "lambda_excess", "r_AOGR": "r_AOGR",
"r_CO2": "r_CO2",
    }
    lo, hi = [], []
    for name in OPT_NAMES:
        r = by_symbol[symbol_map[name]]
        lo.append(float(r["Low"])); hi.append(float(r["High"]))
    return np.array(lo), np.array(hi)


def run_nsga2_for_fuel(
    data: WorkbookData,
    fuel: str,
    echem: ElectrochemParams,
    mode: ModeSettings,
    logger: logging.Logger,
    pop_override: Optional[int] = None,
    gen_override: Optional[int] = None,
) -> Tuple[Any, Any]:
    from pymoo.core.problem import ElementwiseProblem
    from pymoo.algorithms.moo.nsga2 import NSGA2
    from pymoo.optimize import minimize
    from pymoo.termination import get_termination
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting

    xl, xu = optimization_bounds(data)
    pop = int(pop_override or mode.opt_pop)
    gen = int(gen_override or mode.opt_gen)
    all_rows = []
    cache: Dict[Tuple[float, ...], Tuple[np.ndarray, np.ndarray, Dict[str, Any]]] = {}

    class SOFCProblem(ElementwiseProblem):
        def __init__(self):
            super().__init__(
                n_var=len(OPT_NAMES), n_obj=2,
                n_ieq_constr=len(FEASIBILITY_CONSTRAINT_NAMES), xl=xl, xu=xu
            )

        def _evaluate(self, x, out, *args, **kwargs):
            key = tuple(round(float(v), 7) for v in x)
            if key in cache:
                Fv, Gv, _ = cache[key]
                out["F"], out["G"] = Fv, Gv
                return
            ov = dict(zip(OPT_NAMES, map(float, x)))
            ov.update({"f_preref": float(data.model_value("FUEL-003"))})
            inp = default_system_inputs(data, fuel, "C4", ov)
            cap = simulate_integrated_case(data, inp, echem)
            # Matched C0 reference uses the same SOFC operating point for fair CCA.
            ref_ov = {k: ov[k] for k in ["T_SOFC_C", "P_sys_bar", "j_A_cm2", "U_f", "S_C"]}
            ref_ov.update({"r_AOGR": 0.0, "r_CO2": 0.0, "lambda_excess": ov["lambda_excess"]})
            ref = simulate_integrated_case(data, default_system_inputs(data, fuel, "C0", ref_ov), echem)
            cap_e = economic_assessment(data, cap)
            ref_e = economic_assessment(data, ref)

            # Formal electricity-normalized CCA used by NSGA-II
            cca = avoidance_cost(
                cap_e,
                ref_e,
            )

            # Original annual-basis CCA retained for audit only
            cca_annual_basis = avoidance_cost_annual_basis(
                cap_e,
                ref_e,
            )

            eta = safe_float(
                cap.get("eta_el_net"),
                -10.0,
            )

            g_map, _g_failures = integrated_feasibility_constraints(cap)
            g = np.array([g_map[name] for name in FEASIBILITY_CONSTRAINT_NAMES], dtype=float)
            if (
                cap.get("Status") == "ERROR"
                or ref.get("Status") != "PASS"
                or not finite(cca)
            ):
                g = np.maximum(g, 10.0)
                Fv = np.array([10.0, 1e6], dtype=float)
            else:
                Fv = np.array([-eta, cca], dtype=float)
            cache[key] = (
                Fv,
                g,
                {
                    "cap": cap,
                    "ref": ref,
                    "cap_e": cap_e,
                    "ref_e": ref_e,
                    "cca": cca,
                    "cca_annual_basis": cca_annual_basis,
                    **ov,
                },
            )
            out["F"], out["G"] = Fv, g

    for seed in mode.opt_seeds:
        logger.info("NSGA-II %s | seed=%d pop=%d gen=%d", fuel, seed, pop, gen)
        algorithm = NSGA2(pop_size=pop, eliminate_duplicates=True)
        result = minimize(SOFCProblem(), algorithm, get_termination("n_gen", gen), seed=int(seed), verbose=False, save_history=False)
        if result.X is None:
            logger.warning("NSGA-II %s seed %d returned no final solutions.", fuel, seed)
            continue
        X = np.atleast_2d(result.X)
        Fm = np.atleast_2d(result.F)
        for x, fvals in zip(X, Fm):
            key = tuple(round(float(v), 7) for v in x)
            _, g, rec = cache[key]
            cap = rec["cap"]; econ = rec["cap_e"]
            row = {"Fuel": fuel, "Seed": seed, **{n: float(v) for n, v in zip(OPT_NAMES, x)}}
            row.update({
                "Objective_minus_eta": float(fvals[0]), "CO2_avoidance_cost_USD_t": float(fvals[1]),
                "CCA_basis":
                    "Electricity-normalized delta-LCOE / delta-CO2-intensity",

                "CO2_avoidance_cost_annual_basis_USD_t":
                    rec["cca_annual_basis"],

                "C4_Annual_cost_USD_y":
                    rec["cap_e"].get("Annual_cost_USD_y"),

                "C0_Annual_cost_USD_y":
                    rec["ref_e"].get("Annual_cost_USD_y"),

                "C4_Annual_energy_kWh_y":
                    rec["cap_e"].get("Annual_energy_kWh_y"),

                "C0_Annual_energy_kWh_y":
                    rec["ref_e"].get("Annual_energy_kWh_y"),

                "C4_Annual_emissions_tCO2_y":
                    rec["cap_e"].get("Annual_emissions_tCO2_y"),

                "C0_Annual_emissions_tCO2_y":
                    rec["ref_e"].get("Annual_emissions_tCO2_y"),

                "C4_LCOE_USD_kWh":
                    rec["cap_e"].get("LCOE_USD_kWh"),

                "C0_LCOE_USD_kWh":
                    rec["ref_e"].get("LCOE_USD_kWh"),
                "Feasible": bool(cap.get("Status") == "PASS" and np.all(g <= 0.0)), "Max_constraint_violation": float(np.max(g)),
                "Integrated_Status": cap.get("Status"), "Reference_C0_Status": rec["ref"].get("Status"), "Feasibility_failures": cap.get("Feasibility_failures", ""),
                "eta_el_net": cap.get("eta_el_net"),
                "P_net_kW": cap.get("P_net_kW"),
                "Active_area_m2": cap.get("Active_area_m2"),
                "Heat_deficit_kW": cap.get("Heat_deficit_kW"),
                "External_heat_fuel_LHV_kW": cap.get("External_heat_fuel_LHV_kW"),
                "Total_primary_fuel_input_kW": cap.get("Total_primary_fuel_input_kW"),
                "V_cell_V": cap.get("V_cell_V"), "aC_max": cap.get("aC_max"),
                "OTM_area_m2": cap.get("OTM_area_m2"), "CO2_capture_rate": cap.get("CO2_capture_rate"),
                "Dry_CO2_purity": cap.get("Dry_CO2_purity"), "LCOE_USD_kWh": econ.get("LCOE_USD_kWh"),
            })
            all_rows.append(row)

    pareto = pd.DataFrame(all_rows)
    if pareto.empty:
        return pareto, pd.DataFrame()
    feasible = pareto[pareto["Feasible"] == True].copy()
    if feasible.empty:
        logger.warning("NSGA-II %s: no feasible final-front points.", fuel)
        return pareto, pd.DataFrame()

    F = np.column_stack([-feasible["eta_el_net"].values, feasible["CO2_avoidance_cost_USD_t"].values])
    nd_idx = NonDominatedSorting().do(F, only_non_dominated_front=True)
    nd = feasible.iloc[nd_idx].copy().reset_index(drop=True)

    # Knee point: normalized Euclidean distance to the utopia corner.
    a = nd["eta_el_net"].values
    c = nd["CO2_avoidance_cost_USD_t"].values
    an = (a.max() - a) / max(a.max() - a.min(), EPS)
    cn = (c - c.min()) / max(c.max() - c.min(), EPS)
    nd["Knee_distance"] = np.sqrt(an**2 + cn**2)
    knee = nd.sort_values("Knee_distance").head(1).copy()
    logger.info("NSGA-II %s | feasible nondominated=%d | knee eta=%.4f CCA=%.2f USD/t",
                fuel, len(nd), float(knee.iloc[0]["eta_el_net"]), float(knee.iloc[0]["CO2_avoidance_cost_USD_t"]))
    return nd, knee


# -----------------------------------------------------------------------------
# UQ / MORRIS / SOBOL
# -----------------------------------------------------------------------------

UQ_NAMES = [
    "ASR_ref", "i0_an_ref", "j_lim", "eps_HR", "eta_is",
    "sigma_S_m", "membrane_thickness_factor", "stack_CAPEX",
    "fuel_price_USD_GJ", "discount_rate",
]


def uq_bounds(data: WorkbookData, fuel: str) -> Tuple[List[List[float]], Dict[str, str]]:
    u = data.uncertainty
    ou = data.otm_uncertainty
    fuel_param = {"Methane": "methane_fuelprice", "Biogas": "biogas_fuelprice", "Propane": "propane_fuelprice"}[fuel]
    bounds = [
        [float(u["ASR_ref_ohm_cm2"]["Low"]), float(u["ASR_ref_ohm_cm2"]["High"])],
        [float(u["i0_anode_A_cm2"]["Low"]), float(u["i0_anode_A_cm2"]["High"])],
        [float(u["limiting_current_A_cm2"]["Low"]), float(u["limiting_current_A_cm2"]["High"])],
        [float(u["heat_recovery_effectiveness"]["Low"]), float(u["heat_recovery_effectiveness"]["High"])],
        [float(u["compressor_isentropic_efficiency"]["Low"]), float(u["compressor_isentropic_efficiency"]["High"])],
        [float(ou["LSF_sigma_amb_S_m"]["Low"]), float(ou["LSF_sigma_amb_S_m"]["High"])],
        [1.0 + float(ou["membrane_thickness_tolerance_fraction"]["Low"]), 1.0 + float(ou["membrane_thickness_tolerance_fraction"]["High"])],
        [float(u["stack_CAPEX"]["Low"]), float(u["stack_CAPEX"]["High"])],
        [float(u[fuel_param]["Low"]), float(u[fuel_param]["High"])],
        [float(u["discount_rate"]["Low"]), float(u["discount_rate"]["High"])],
    ]
    dists = {name: "uniform" for name in UQ_NAMES}
    return bounds, dists


def triangular_or_uniform(rng: Any, low: float, base: float, high: float, distribution: str, n: int) -> np.ndarray:
    d = distribution.lower()
    if "triangular" in d:
        return rng.triangular(low, base, high, n)
    return rng.uniform(low, high, n)


def monte_carlo_samples(data: WorkbookData, fuel: str, n: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    u, ou = data.uncertainty, data.otm_uncertainty
    fuel_param = {"Methane": "methane_fuelprice", "Biogas": "biogas_fuelprice", "Propane": "propane_fuelprice"}[fuel]
    rows = []
    specs = [
        (u["ASR_ref_ohm_cm2"], None),
        (u["i0_anode_A_cm2"], None),
        (u["limiting_current_A_cm2"], None),
        (u["heat_recovery_effectiveness"], None),
        (u["compressor_isentropic_efficiency"], None),
        (ou["LSF_sigma_amb_S_m"], None),
        (ou["membrane_thickness_tolerance_fraction"], "factor"),
        (u["stack_CAPEX"], None),
        (u[fuel_param], None),
        (u["discount_rate"], None),
    ]
    cols = []
    for rec, transform in specs:
        arr = triangular_or_uniform(rng, float(rec["Low"]), float(rec["Base"]), float(rec["High"]), str(rec["Distribution"]), n)
        if transform == "factor":
            arr = 1.0 + arr
        cols.append(arr)
    return np.column_stack(cols)


def evaluate_uq_matrix(
    data: WorkbookData,
    fuel: str,
    base_inp: SystemInputs,
    echem: ElectrochemParams,
    X: np.ndarray,
    logger: logging.Logger,
    label: str,
) -> Any:
    """Evaluate UQ samples without inserting artificial numerical penalties.

    Failed simulations remain NaN and are explicitly flagged. This is essential
    because structured Morris/Sobol designs must never be contaminated by fake
    values such as LCOE=1000 or OTM area=1e6.
    """
    rows = []
    invalid = 0
    for i, x in enumerate(np.asarray(X)):
        vals = dict(zip(UQ_NAMES, map(float, x)))
        inp = dataclasses.replace(
            base_inp,
            eps_HR=vals["eps_HR"], eta_is=vals["eta_is"], sigma_S_m=vals["sigma_S_m"],
            membrane_thickness_um=base_inp.membrane_thickness_um * vals["membrane_thickness_factor"],
        )
        try:
            res = simulate_integrated_case(data, inp, echem, echem_overrides={
                "ASR_ref": vals["ASR_ref"], "i0_an_ref": vals["i0_an_ref"], "j_lim": vals["j_lim"]
            })
            econ = economic_assessment(data, res, {
                "stack_CAPEX": vals["stack_CAPEX"], "fuel_price_USD_GJ": vals["fuel_price_USD_GJ"],
                "discount_rate": vals["discount_rate"],
            })
        except Exception as exc:
            res = {"Status": "ERROR", "Failure": f"{type(exc).__name__}: {exc}"}
            econ = {"LCOE_USD_kWh": float("nan")}

        eta = safe_float(res.get("eta_el_net"), float("nan"))
        lcoe = safe_float(econ.get("LCOE_USD_kWh"), float("nan"))
        ccr = safe_float(res.get("CO2_capture_rate"), float("nan"))
        area = safe_float(res.get("OTM_area_m2"), float("nan"))
        ac = safe_float(res.get("aC_max"), float("nan"))
        valid_numeric = (
            res.get("Status") != "ERROR"
            and all(finite(v) for v in [eta, lcoe, ccr, area, ac])
        )
        if not valid_numeric:
            invalid += 1

        row = {"Fuel": fuel, "Analysis": label, "Sample": i, **vals}
        row.update({
            "Status": res.get("Status", "ERROR"),
            "Feasible": bool(res.get("Status") == "PASS"),
            "Valid_numeric": bool(valid_numeric),
            "Failure": res.get("Failure", ""),
            "Feasibility_failures": res.get("Feasibility_failures", ""),
            "eta_el_net": eta if finite(eta) else np.nan,
            "LCOE_USD_kWh": lcoe if finite(lcoe) else np.nan,
            "CO2_capture_rate": ccr if finite(ccr) else np.nan,
            "OTM_area_m2": area if finite(area) else np.nan,
            "aC_max": ac if finite(ac) else np.nan,
        })
        rows.append(row)

    logger.info("UQ %s %s | %d evals | invalid/error=%d", fuel, label, len(rows), invalid)
    return pd.DataFrame(rows)


def _finite_stats(df: Any, column: str) -> Dict[str, float]:
    vals = pd.to_numeric(df[column], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if len(vals) == 0:
        return {"mean": np.nan, "p05": np.nan, "p50": np.nan, "p95": np.nan, "n": 0}
    return {
        "mean": float(vals.mean()),
        "p05": float(vals.quantile(0.05)),
        "p50": float(vals.quantile(0.50)),
        "p95": float(vals.quantile(0.95)),
        "n": int(len(vals)),
    }


def _skipped_sensitivity_table(
    fuel: str, analysis: str, invalid_n: int, total_n: int, reason: str
) -> Any:
    rows = []
    for name in UQ_NAMES:
        row = {
            "Fuel": fuel, "Parameter": name,
            "Analysis_Status": "SKIPPED_INVALID_MODEL_EVALUATIONS",
            "N_total": int(total_n), "N_invalid": int(invalid_n), "Reason": reason,
        }
        if analysis == "MORRIS":
            row.update({"LCOE_mu_star": np.nan, "LCOE_sigma": np.nan,
                        "eta_mu_star": np.nan, "eta_sigma": np.nan})
        else:
            row.update({
                "LCOE_S1": np.nan, "LCOE_S1_conf": np.nan,
                "LCOE_ST": np.nan, "LCOE_ST_conf": np.nan,
                "eta_S1": np.nan, "eta_S1_conf": np.nan,
                "eta_ST": np.nan, "eta_ST_conf": np.nan,
                "Estimator_warning": "NOT_COMPUTED",
            })
        rows.append(row)
    return pd.DataFrame(rows)


def run_uq_for_fuel(
    data: WorkbookData,
    fuel: str,
    base_input: SystemInputs,
    echem: ElectrochemParams,
    mode: ModeSettings,
    logger: logging.Logger,
) -> Tuple[Any, Any, Any, Any]:

    # ==========================================================
    # V1.0.5 MANUAL UQ SETTING
    #
    # MONTE CARLO = OFF
    # MORRIS      = ON
    # SOBOL       = OFF
    #
    # Morris is retained as the formal global sensitivity method
    # because the integrated SOFC-OTM-CCS model is computationally
    # expensive.
    # ==========================================================

    from SALib.sample import morris as morris_sample
    from SALib.analyze import morris as morris_analyze

    logger.info(
        "Sensitivity %s | MONTE CARLO=OFF | MORRIS=ON | SOBOL=OFF",
        fuel
    )

    # Empty outputs retained for compatibility with the existing
    # Excel/result-writing functions.
    mc_summary = pd.DataFrame()
    sobol_df = pd.DataFrame()

    # ----------------------------------------------------------
    # Define uncertainty/sensitivity problem
    # ----------------------------------------------------------

    bounds, _ = uq_bounds(
        data,
        fuel
    )

    problem = {
        "num_vars": len(UQ_NAMES),
        "names": UQ_NAMES,
        "bounds": bounds,
    }

    # ----------------------------------------------------------
    # MORRIS GLOBAL SENSITIVITY ANALYSIS
    # ----------------------------------------------------------

    Xm = morris_sample.sample(
        problem,
        N=mode.morris_n,
        num_levels=4,
        optimal_trajectories=None,
        local_optimization=False,
        seed=RANDOM_SEED,
    )

    dm = evaluate_uq_matrix(
        data,
        fuel,
        base_input,
        echem,
        Xm,
        logger,
        "MORRIS",
    )

    morris_invalid = int(
        (dm["Valid_numeric"] != True).sum()
    )

    if morris_invalid > 0:

        logger.warning(
            "Morris %s skipped: %d/%d evaluations invalid; "
            "no artificial penalty used.",
            fuel,
            morris_invalid,
            len(dm),
        )

        morris_df = _skipped_sensitivity_table(
            fuel,
            "MORRIS",
            morris_invalid,
            len(dm),
            "Structured Morris design contains invalid model outputs.",
        )

    else:

        Y_lcoe = dm[
            "LCOE_USD_kWh"
        ].to_numpy(dtype=float)

        Y_eta = dm[
            "eta_el_net"
        ].to_numpy(dtype=float)

        Si_lcoe = morris_analyze.analyze(
            problem,
            Xm,
            Y_lcoe,
            conf_level=0.95,
            print_to_console=False,
            num_levels=4,
            seed=RANDOM_SEED,
        )

        Si_eta = morris_analyze.analyze(
            problem,
            Xm,
            Y_eta,
            conf_level=0.95,
            print_to_console=False,
            num_levels=4,
            seed=RANDOM_SEED,
        )

        morris_rows = []

        for i, name in enumerate(UQ_NAMES):

            morris_rows.append({
                "Fuel": fuel,
                "Parameter": name,
                "Analysis_Status": "PASS",
                "N_total": len(dm),
                "N_invalid": 0,
                "Reason": "",

                "LCOE_mu_star":
                    float(Si_lcoe["mu_star"][i]),

                "LCOE_sigma":
                    float(Si_lcoe["sigma"][i]),

                "eta_mu_star":
                    float(Si_eta["mu_star"][i]),

                "eta_sigma":
                    float(Si_eta["sigma"][i]),
            })

        morris_df = pd.DataFrame(
            morris_rows
        ).sort_values(
            "LCOE_mu_star",
            ascending=False,
        )

    # UQ_Raw will now contain Morris evaluations only.
    raw = dm.copy()

    logger.info(
        "Sensitivity %s COMPLETE | Morris evaluations=%d | "
        "Monte Carlo skipped | Sobol skipped",
        fuel,
        len(dm),
    )

    return (
        raw,
        mc_summary,
        morris_df,
        sobol_df,
    )


# -----------------------------------------------------------------------------
# RESULTS / FIGURES
# -----------------------------------------------------------------------------


def dataframe_safe_for_excel(df: Any) -> Any:
    if df is None:
        return pd.DataFrame()
    out = df.copy()
    # Remove embedded Stream debug objects if present.
    for c in list(out.columns):
        if c.startswith("_"):
            out.drop(columns=[c], inplace=True)
    return out


def write_results_workbook(path: Path, tables: Mapping[str, Any], logger: logging.Logger) -> None:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, df in tables.items():
            d = dataframe_safe_for_excel(df)
            safe_name = name[:31]
            d.to_excel(writer, sheet_name=safe_name, index=False)
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path)
        for ws in wb.worksheets:
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = cell.font.copy(bold=True)
            for col in ws.columns:
                letter = col[0].column_letter
                maxlen = min(42, max(10, max(len(str(c.value)) if c.value is not None else 0 for c in col[:200]) + 2))
                ws.column_dimensions[letter].width = maxlen
            ws.auto_filter.ref = ws.dimensions
        wb.save(path)
    except Exception as e:
        logger.warning("Excel styling skipped: %s", e)


def save_figure(fig, basepath: Path):
    fig.savefig(str(basepath.with_suffix(".png")), dpi=300, bbox_inches="tight")
    if SAVE_TIFF_600DPI:
        fig.savefig(str(basepath.with_suffix(".tiff")), dpi=600, bbox_inches="tight")


def make_figures(outdir: Path, baseline: Any, pol_valid: Any, reform_detail: Any, pareto: Any, morris: Any, sobol: Any, logger: logging.Logger) -> None:
    import matplotlib.pyplot as plt
    figdir = outdir / "figures"

    try:
        if pol_valid is not None and len(pol_valid):
            fig, ax = plt.subplots(figsize=(6.2, 5.2))
            ax.scatter(pol_valid["Cell_Voltage_V"], pol_valid["Predicted_V"], s=18, alpha=0.65)
            lo = min(pol_valid["Cell_Voltage_V"].min(), pol_valid["Predicted_V"].min())
            hi = max(pol_valid["Cell_Voltage_V"].max(), pol_valid["Predicted_V"].max())
            ax.plot([lo, hi], [lo, hi], linewidth=1)
            ax.set_xlabel("Reference voltage (V)"); ax.set_ylabel("Predicted voltage (V)")
            ax.set_title("SOFC internal QA: held-out polarization")
            ax.grid(alpha=0.25)
            save_figure(fig, figdir / "Fig_SOFC_Polarization_Validation")
            plt.close(fig)
    except Exception as e:
        logger.warning("Polarization figure failed: %s", e)

    try:
        if reform_detail is not None and len(reform_detail):
            fig, ax = plt.subplots(figsize=(6.2, 5.2))
            ax.scatter(reform_detail["Observed_molpct"], reform_detail["Predicted_molpct"], s=13, alpha=0.55)
            lo = min(reform_detail["Observed_molpct"].min(), reform_detail["Predicted_molpct"].min())
            hi = max(reform_detail["Observed_molpct"].max(), reform_detail["Predicted_molpct"].max())
            ax.plot([lo, hi], [lo, hi], linewidth=1)
            ax.set_xlabel("Reference dry species (mol%)"); ax.set_ylabel("Cantera equilibrium (mol%)")
            ax.set_title("Reforming internal QA")
            ax.grid(alpha=0.25)
            save_figure(fig, figdir / "Fig_Reforming_Validation")
            plt.close(fig)
    except Exception as e:
        logger.warning("Reforming figure failed: %s", e)

    try:
        if baseline is not None and len(baseline):
            b = baseline[baseline["Configuration"].isin(["C0", "C1", "C2", "C3", "C4"])].copy()
            fig, ax = plt.subplots(figsize=(7.4, 5.2))
            for fuel, d in b.groupby("Fuel"):
                d = d.copy()
                order = {"C0":0, "C1":1, "C2":2, "C3":3, "C4":4}
                d["ord"] = d["Configuration"].map(order)
                d = d.sort_values("ord")
                ax.plot(d["Configuration"], 100*d["eta_el_net"], marker="o", label=fuel)
            ax.set_ylabel("Net electrical efficiency (%)")
            ax.set_xlabel("Configuration")
            ax.set_title("Equal-LHV multi-fuel configuration comparison")
            ax.legend(); ax.grid(alpha=0.25)
            save_figure(fig, figdir / "Fig_Configurations_Efficiency")
            plt.close(fig)
    except Exception as e:
        logger.warning("Baseline comparison figure failed: %s", e)

    try:
        if pareto is not None and len(pareto):
            fig, ax = plt.subplots(figsize=(7.0, 5.3))
            for fuel, d in pareto.groupby("Fuel"):
                ax.scatter(d["CO2_avoidance_cost_USD_t"], 100*d["eta_el_net"], s=22, alpha=0.7, label=fuel)
            ax.set_xlabel("CO2 avoidance cost (USD/tCO2)")
            ax.set_ylabel("Net electrical efficiency (%)")
            ax.set_title("C4 NSGA-II Pareto solutions")
            ax.legend(); ax.grid(alpha=0.25)
            save_figure(fig, figdir / "Fig_NSGAII_Pareto")
            plt.close(fig)
    except Exception as e:
        logger.warning("Pareto figure failed: %s", e)

    try:
        if sobol is not None and len(sobol):
            d0 = sobol.copy()
            if "Analysis_Status" in d0.columns:
                d0 = d0[d0["Analysis_Status"] == "PASS"]
            if "Estimator_warning" in d0.columns:
                d0 = d0[d0["Estimator_warning"].fillna("") == ""]
            d0["LCOE_ST"] = pd.to_numeric(d0["LCOE_ST"], errors="coerce")
            d0 = d0[np.isfinite(d0["LCOE_ST"]) & (d0["LCOE_ST"].abs() <= 2.0)]
            if len(d0):
                d = d0.groupby("Parameter", as_index=False)["LCOE_ST"].mean().sort_values("LCOE_ST", ascending=True)
                fig, ax = plt.subplots(figsize=(7.2, 5.6))
                ax.barh(d["Parameter"], d["LCOE_ST"])
                ax.set_xlabel("Mean Sobol total-order index, LCOE")
                ax.set_title("Global sensitivity of LCOE")
                ax.grid(axis="x", alpha=0.25)
                save_figure(fig, figdir / "Fig_Sobol_LCOE")
                plt.close(fig)
            else:
                logger.warning("Sobol figure skipped: no stable finite total-order indices available.")
    except Exception as e:
        logger.warning("Sobol figure failed: %s", e)


# -----------------------------------------------------------------------------
# MAIN STUDY RUNNER
# -----------------------------------------------------------------------------


def package_environment(outdir: Path, versions: Mapping[str, str], excel_path: Path, logger: logging.Logger) -> None:
    manifest = {
        "script_version": SCRIPT_VERSION,
        "timestamp": datetime.now().isoformat(),
        "platform": platform.platform(),
        "python_executable": sys.executable,
        "working_directory": str(Path.cwd()),
        "excel": str(excel_path),
        "excel_sha256": sha256_file(excel_path),
        "omr_upstream_repository": OMR_UPSTREAM_REPOSITORY,
        "omr_upstream_commit": OMR_UPSTREAM_COMMIT,
        "versions": dict(versions),
        "biogas_fossil_carbon_fraction": BIOGAS_FOSSIL_CARBON_FRACTION,
    }
    (outdir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    try:
        freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, timeout=60)
        (outdir / "pip_freeze.txt").write_text(freeze.stdout, encoding="utf-8")
    except Exception as e:
        logger.warning("pip freeze capture failed: %s", e)
    try:
        conda = shutil.which("conda")
        if conda:
            proc = subprocess.run([conda, "list", "--explicit"], capture_output=True, text=True, timeout=90)
            (outdir / "conda_explicit.txt").write_text(proc.stdout, encoding="utf-8")
    except Exception as e:
        logger.warning("conda environment export failed: %s", e)


def build_validation_summary(
    reform_summary: Any,
    coking_summary: Any,
    otm_summary: Any,
    pol_valid: Any,
    baseline: Any,
) -> Any:
    rows = []
    for _, r in reform_summary.iterrows():
        rows.append({"Gate": f"Reforming_{r['Fuel']}", "Type":"SOFT_INTERNAL_QA", "Pass": bool(r["Pass_Internal_QA"]), "Metric": f"R2={r['R2']:.4f}; MAPE={r['MAPE_pct']:.2f}%", "Publication_Eligible": False})
    if len(coking_summary):
        r = coking_summary.iloc[0]
        rows.append({"Gate":"Carbon_Risk_Internal", "Type":"SAFETY_QA", "Pass":bool(r["Pass_Internal_QA"]), "Metric":f"Accuracy={r['Accuracy']:.4f}; FNR={r['False_Negative_Rate']:.4f}", "Publication_Eligible": False})
    if len(otm_summary):
        r = otm_summary.iloc[0]
        rows.append({"Gate":"OTM_Standalone", "Type":"HARD", "Pass":bool(r["Pass"]), "Metric":f"{r['Passed']}/{r['Cases']} cases", "Publication_Eligible": True})
    if pol_valid is not None and len(pol_valid):
        m = metrics_regression(pol_valid["Cell_Voltage_V"], pol_valid["Predicted_V"])
        rows.append({"Gate":"SOFC_Polarization_Internal", "Type":"SOFT_INTERNAL_QA", "Pass":bool(m["R2"]>=0.985 and m["RMSE"]<=0.020), "Metric":f"R2={m['R2']:.4f}; RMSE={m['RMSE']:.4f} V", "Publication_Eligible": False})
    if baseline is not None and len(baseline):
        b = baseline.copy()
        rows += [
            {"Gate":"Integrated_Mass", "Type":"HARD", "Pass":bool((b["Mass_balance_error_pct"]<=0.10).all()), "Metric":f"max={b['Mass_balance_error_pct'].max():.4g}%", "Publication_Eligible": True},
            {"Gate":"Integrated_Elements", "Type":"HARD", "Pass":bool((b["Max_element_error_pct"]<=0.10).all()), "Metric":f"max={b['Max_element_error_pct'].max():.4g}%", "Publication_Eligible": True},
            {"Gate":"Integrated_Energy", "Type":"HARD", "Pass":bool((b["Energy_balance_error_pct"]<=1.0).all()), "Metric":f"max={b['Energy_balance_error_pct'].max():.4g}%", "Publication_Eligible": True},
            {"Gate":"Physical_Feasibility", "Type":"HARD", "Pass":bool((b["Status"]=="PASS").all()), "Metric":f"PASS={(b['Status']=='PASS').sum()}/{len(b)}", "Publication_Eligible": True},
        ]
    return pd.DataFrame(rows)


def run_study(args) -> Path:
    mode_name = str(args.mode or DEFAULT_RUN_MODE).upper()
    if mode_name not in MODE_SETTINGS:
        raise ValueError(f"Unknown mode {mode_name}; choose SMOKE, PILOT or FULL.")
    mode = MODE_SETTINGS[mode_name]
    if args.opt_pop:
        mode = dataclasses.replace(mode, opt_pop=int(args.opt_pop))
    if args.opt_gen:
        mode = dataclasses.replace(mode, opt_gen=int(args.opt_gen))
    if args.mc_samples:
        mode = dataclasses.replace(mode, mc_samples=int(args.mc_samples))
    if args.sobol_n:
        mode = dataclasses.replace(mode, sobol_n=int(args.sobol_n))

    outdir = new_results_dir(mode_name, args.output_dir)
    logger = configure_logging(outdir)
    logger.info("="*78)
    logger.info("%s", SCRIPT_VERSION)
    logger.info("RUN MODE: %s", mode_name)
    logger.info("="*78)

    versions = import_required_stack()
    logger.info("Python: %s", versions.get("python"))
    logger.info("Cantera: %s | OMR: %s", versions.get("cantera"), versions.get("OMR_model_path"))
    logger.info("OMR SHA256: %s", versions.get("OMR_model_sha256"))

    excel = locate_excel(args.excel)
    data = load_workbook_contract(excel, logger)
    run_v105_patch_selftests(logger)
    package_environment(outdir, versions, excel, logger)

    # Copy the exact inputs and script into the result package for reproducibility.
    shutil.copy2(excel, outdir / excel.name)
    try:
        shutil.copy2(Path(__file__).resolve(), outdir / Path(__file__).name)
    except Exception:
        pass

    # 1. Component validation and SOFC calibration.
    echem, pol_train, pol_valid = calibrate_sofc_internal(data, mode, logger)
    pol_params_df = pd.DataFrame([dataclasses.asdict(echem)])
    reform_detail, reform_summary = validate_reforming(data, mode, outdir, logger)
    coking_detail, coking_summary = validate_coking(data, mode, logger)
    otm_detail, otm_summary = validate_otm_standalone(data, logger)
    if STRICT_OMR_STANDALONE_GATE and len(otm_summary) and not bool(otm_summary.iloc[0]["Pass"]):
        raise RuntimeError("Hard OTM standalone validation gate failed. Optimization is blocked.")

    # 2. Equal-LHV C0-C4 baseline comparison.
    baseline = run_baseline_matrix(data, echem, logger)
    # Additional common-total-SOFC-active-area sensitivity.
    common_area_df, common_area_m2 = run_common_active_area_check(
        data,
        echem,
        baseline,
        logger,
    )
    # TESPy independent cross-check on the first physically meaningful compressed-air baseline.
    tespy_rows = []
    try:
        ref = baseline[(baseline["Fuel"]=="Methane") & (baseline["Configuration"]=="C0")].iloc[0]
        # Reconstruct approximate cathode-air mass from CoolProp power basis by running the case with streams.
        inp_ref = default_system_inputs(data, "Methane", "C0")
        dbg = simulate_integrated_case(data, inp_ref, echem, return_streams=True)
        cath = dbg.get("_streams", {}).get("cathode_in")
        if cath:
            mdot = stream_mass_kg_s(Stream(cath.moles, 25.0, 1.0, "TESPy_basis"))
            tp, status = tespy_air_compressor_crosscheck(mdot, 25.0, 1.0, inp_ref.P_sys_bar, inp_ref.eta_is)
            tespy_rows.append({"Check":"Cathode air compressor", "CoolProp_kW":ref["P_cathode_compressor_kW"], "TESPy_kW":tp, "TESPy_status":status,
                               "Difference_pct":100*abs(tp-ref["P_cathode_compressor_kW"])/max(abs(ref["P_cathode_compressor_kW"]),EPS) if finite(tp) else np.nan})
            logger.info("TESPy BOP cross-check: %s", status)
    except Exception as e:
        tespy_rows.append({"Check":"Cathode air compressor", "TESPy_status":f"ERROR:{e}"})
        logger.warning("TESPy cross-check failed: %s", e)
    tespy_df = pd.DataFrame(tespy_rows)

    # 3. Broad C2 design-space screen using workbook SMOKE/PILOT/FULL allocation.
    design = pd.DataFrame()
    if not args.skip_design:
        design = run_design_sweep(data, echem, mode, logger)

    # 4. C4 NSGA-II optimization for all three fuels.
    pareto_all, knee_all = [], []
    if not args.skip_optimization:
        for fuel in ["Methane", "Biogas", "Propane"]:
            p, k = run_nsga2_for_fuel(data, fuel, echem, mode, logger, args.opt_pop, args.opt_gen)
            if len(p): pareto_all.append(p)
            if len(k): knee_all.append(k)
    pareto = pd.concat(pareto_all, ignore_index=True) if pareto_all else pd.DataFrame()
    knees = pd.concat(knee_all, ignore_index=True) if knee_all else pd.DataFrame()

    # 5. UQ / Morris / Sobol around each selected C4 knee. If optimization was
    # skipped or produced no feasible knee, use the V8 C4 baseline.
    uq_raw_all, uq_summary_all, morris_all, sobol_all = [], [], [], []
    if not args.skip_uq:
        for fuel in ["Methane", "Biogas", "Propane"]:
            if len(knees) and fuel in set(knees["Fuel"]):
                kr = knees[knees["Fuel"]==fuel].iloc[0]
                ov = {n: float(kr[n]) for n in OPT_NAMES}
                ov.update({"f_preref": float(data.model_value("FUEL-003"))})
                base_inp = default_system_inputs(data, fuel, "C4", ov)
            else:
                base_inp = default_system_inputs(data, fuel, "C4")
            raw, summ, mor, sob = run_uq_for_fuel(data, fuel, base_inp, echem, mode, logger)
            uq_raw_all.append(raw); uq_summary_all.append(summ); morris_all.append(mor); sobol_all.append(sob)
    uq_raw = pd.concat(uq_raw_all, ignore_index=True) if uq_raw_all else pd.DataFrame()
    uq_summary = pd.concat(uq_summary_all, ignore_index=True) if uq_summary_all else pd.DataFrame()
    morris_df = pd.concat(morris_all, ignore_index=True) if morris_all else pd.DataFrame()
    sobol_df = pd.concat(sobol_all, ignore_index=True) if sobol_all else pd.DataFrame()

    validation_summary = build_validation_summary(reform_summary, coking_summary, otm_summary, pol_valid, baseline)

    env_df = pd.DataFrame([{"Item":k, "Value":v} for k,v in versions.items()])
    run_df = pd.DataFrame([{
        "Script_Version": SCRIPT_VERSION, "Run_Mode": mode_name, "Timestamp": datetime.now().isoformat(),
        "Workbook": str(excel), "Workbook_SHA256": sha256_file(excel),
        "OMR_Commit": OMR_UPSTREAM_COMMIT, "Biogas_Fossil_Carbon_Fraction": BIOGAS_FOSSIL_CARBON_FRACTION,
        "Design_rows": mode.design_rows, "Optimization_pop": mode.opt_pop, "Optimization_gen": mode.opt_gen,
        "Optimization_seeds": str(mode.opt_seeds), "MC_samples": mode.mc_samples, "Morris_N": mode.morris_n, "Sobol_N": mode.sobol_n,
    }])

    tables = {
        "Run_Summary": run_df,
        "Environment": env_df,
        "Validation_Summary": validation_summary,
        "SOFC_Fitted_Params": pol_params_df,
        "SOFC_Train_QA": pol_train,
        "SOFC_Heldout_QA": pol_valid,
        "Reforming_Summary": reform_summary,
        "Reforming_Detail": reform_detail,
        "Coking_Summary": coking_summary,
        "Coking_Detail": coking_detail,
        "OTM_Validation": otm_detail,
        "TESPy_Crosscheck": tespy_df,
        "Baseline_C0_C4": baseline,
        "Common_Active_Area": common_area_df,
        "Design_Sweep_C2": design,
        "NSGAII_Pareto": pareto,
        "NSGAII_Knee": knees,
        "UQ_MC_Summary": uq_summary,
        "UQ_Raw": uq_raw,
        "Morris": morris_df,
        "Sobol": sobol_df,
    }
    results_xlsx = outdir / f"{SCRIPT_VERSION}_{mode_name}_RESULTS.xlsx"
    write_results_workbook(results_xlsx, tables, logger)

    # Also write important CSVs for auditability and easy post-processing.
    for name in ["Validation_Summary", "Baseline_C0_C4", "Common_Active_Area", "Design_Sweep_C2", "NSGAII_Pareto", "NSGAII_Knee", "UQ_MC_Summary", "Morris", "Sobol"]:
        df = dataframe_safe_for_excel(tables[name])
        if len(df):
            df.to_csv(outdir / "tables" / f"{name}.csv", index=False)

    make_figures(outdir, baseline, pol_valid, reform_detail, pareto, morris_df, sobol_df, logger)

    # Machine-readable final status.
    hard = validation_summary[validation_summary["Type"]=="HARD"] if len(validation_summary) else pd.DataFrame()
    final_status = {
        "script_version": SCRIPT_VERSION,
        "mode": mode_name,
        "hard_validation_pass": bool(hard["Pass"].all()) if len(hard) else False,
        "hard_validation_table": hard.to_dict("records") if len(hard) else [],
        "baseline_pass_cases": int(np.sum(baseline["Status"]=="PASS")) if len(baseline) else 0,
        "baseline_total_cases": int(len(baseline)),
        "pareto_points": int(len(pareto)),
        "knee_points": int(len(knees)),
        "results_workbook": str(results_xlsx),
    }
    (outdir / "FINAL_STATUS.json").write_text(json.dumps(final_status, indent=2), encoding="utf-8")

    # Zip complete package.
    zip_base = outdir.parent / outdir.name
    zip_path = shutil.make_archive(str(zip_base), "zip", root_dir=outdir)
    logger.info("="*78)
    logger.info("RUN COMPLETE")
    logger.info("Results workbook : %s", results_xlsx)
    logger.info("Results package  : %s", zip_path)
    logger.info("Hard validation : %s", "PASS" if final_status["hard_validation_pass"] else "REVIEW/FAIL")
    logger.info("="*78)
    return Path(zip_path)


# -----------------------------------------------------------------------------
# COMMAND LINE
# -----------------------------------------------------------------------------


def parse_args(argv: Optional[Sequence[str]] = None):
    p = argparse.ArgumentParser(description=SCRIPT_VERSION)
    p.add_argument("--mode", choices=["SMOKE", "PILOT", "FULL"], default=DEFAULT_RUN_MODE)
    p.add_argument("--excel", default=None, help="Path to SOFC_External_Data_Robust_V8_0D_READY.xlsx")
    p.add_argument("--output-dir", default=None)
    p.add_argument("--skip-design", action="store_true")
    p.add_argument("--skip-optimization", action="store_true")
    p.add_argument("--skip-uq", action="store_true")
    p.add_argument("--opt-pop", type=int, default=None)
    p.add_argument("--opt-gen", type=int, default=None)
    p.add_argument("--mc-samples", type=int, default=None)
    p.add_argument("--sobol-n", type=int, default=None)
    # Spyder/IPython can append arguments not belonging to the script. Ignore them.
    args, unknown = p.parse_known_args(argv)
    return args


def main():
    args = parse_args()
    try:
        zip_path = run_study(args)
        print(f"\n{SCRIPT_VERSION} finished successfully.")
        print(f"Result package: {zip_path}")
    except Exception as e:
        print("\n" + "="*78)
        print(f"{SCRIPT_VERSION} FAILED")
        print("="*78)
        print(f"{type(e).__name__}: {e}")
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
