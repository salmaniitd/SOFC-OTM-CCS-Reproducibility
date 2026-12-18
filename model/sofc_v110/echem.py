"""Electrochemistry wrapper for the V1.1.0 plant: equilibrium utilisation path, equipotential 1-D voltage, parameters.

Production cell parameters (PRODUCTION) are written by S6 (calibration on measured Del Zotto data, grouped hold-out);
see production_cell_params.json beside this file. The published KIT exponents/activation energies are fixed.
"""
from __future__ import annotations
import json, math, os, sys
from dataclasses import replace
import numpy as np
import cantera as ct

from .echem_core import CellParams, KIT_R, SP, losses_grid, nernst_states, equipotential

_HERE = os.path.dirname(os.path.abspath(__file__))
J_GRID = np.concatenate([[0.0], np.geomspace(1e-4, 3.0, 79)])


def _load_production():
    f = os.path.join(_HERE, "production_cell_params.json")
    if os.path.exists(f):
        d = json.load(open(f, encoding="utf-8"))
        return replace(KIT_R, **{k: float(v) for k, v in d["params"].items()})
    return KIT_R


PRODUCTION = _load_production()
_G = {}


def _gas():
    if "g" not in _G:
        _G["g"] = ct.Solution("gri30.yaml")
    return _G["g"]


def o2_demand_x(X):
    g = _gas(); d = 0.0
    for s, x in X.items():
        i = g.species_index(s)
        nu = g.n_atoms(i, "C") + g.n_atoms(i, "H") / 4.0 - g.n_atoms(i, "O") / 2.0
        if nu > 0:
            d += x * nu
    return d


def path(T_K, P_bar, X_in, u_max, n_u):
    """Equilibrium anode-gas states along utilisation u in [0, u_max] (per mole of inlet gas)."""
    g = _gas(); dem = o2_demand_x(X_in)
    us = np.linspace(0.0, u_max, n_u); rows = []
    for u in us:
        comp = dict(X_in); comp["O2"] = comp.get("O2", 0.0) + u * dem
        tot = sum(comp.values())
        g.TPX = T_K, P_bar * 1e5, {k: v / tot for k, v in comp.items() if v > 0}
        g.equilibrate("TP")
        rows.append([float(g.X[g.species_index(s)]) for s in SP])
    return us, np.array(rows)


def nernst(T_K, P_bar, row, pO2_bar, E0):
    X = np.atleast_2d(row)
    return float(nernst_states(T_K, X, pO2_bar, P_bar, E0)[0])


def cell_voltage_1d(T_K, P_bar, us, X, E0, pO2_frac, j_avg, params=None):
    p = params or PRODUCTION
    P_atm = P_bar / 1.01325
    E_u = nernst_states(T_K, X, pO2_frac * P_bar, P_bar, E0)
    eta, _ = losses_grid(T_K, J_GRID, X, pO2_frac * P_atm, p, P_atm=P_atm)
    return equipotential(us, E_u, eta, J_GRID, j_avg)


_OMR = {}


def SIMULATE_OMR():
    if "f" not in _OMR:
        d = os.path.join(_HERE, "..", "omr_pinned")
        if not os.path.isdir(d):
            d = os.environ.get("SOFC_OMR_DIR", d)
        sys.path.insert(0, os.path.abspath(d))
        import hashlib
        src = os.path.join(os.path.abspath(d), "OMR_model.py")
        h = hashlib.sha256(open(src, "rb").read()).hexdigest()
        if h != "2aa3b4494a1451eda8e373ab465ca360dc05a6fd2a278501bd4520ba2d0aee65":
            raise RuntimeError(f"OMR_model.py hash mismatch: {h}")
        from OMR_model import Simulate_OMR
        _OMR["f"] = Simulate_OMR
    return _OMR["f"]
