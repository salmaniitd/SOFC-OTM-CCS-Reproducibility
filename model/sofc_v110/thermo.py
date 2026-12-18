"""Thermochemistry and stream utilities for SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0.

Numerically identical re-implementations of the V1.0.8 helpers (same GRI-Mech 3.0 data, same equations) but with
cached Cantera objects (V1.0.8 created a new ct.Solution in most calls). Equivalence is tested in
tests/test_v110_equivalence.py against the frozen V1.0.8 functions.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Dict, Mapping
import numpy as np
import cantera as ct

EPS = 1.0e-20
R = 8.31446261815324
F = 96485.33212331002
_G = {}


def gas():
    g = _G.get("gas")
    if g is None:
        g = ct.Solution("gri30.yaml"); _G["gas"] = g
    return g


def gas2():
    g = _G.get("gas2")
    if g is None:
        g = ct.Solution("gri30.yaml"); _G["gas2"] = g
    return g


def graphite():
    g = _G.get("graphite")
    if g is None:
        g = ct.Solution("graphite.yaml"); _G["graphite"] = g
    return g


_ATOMS: Dict = {}
_MW: Dict = {}


def atoms(sp, el):
    k = (sp, el)
    if k not in _ATOMS:
        g = gas()
        try:
            _ATOMS[k] = float(g.n_atoms(sp, el))
        except Exception:
            _ATOMS[k] = 0.0
    return _ATOMS[k]


def mw(sp):
    if sp not in _MW:
        g = gas(); _MW[sp] = float(g.molecular_weights[g.species_index(sp)]) / 1000.0
    return _MW[sp]


@dataclass
class Stream:
    moles: Dict[str, float]
    T_C: float
    P_bar: float
    name: str = ""

    @property
    def n(self):
        return float(sum(max(0.0, v) for v in self.moles.values()))

    def x(self):
        n = self.n
        return {k: v / n for k, v in self.moles.items() if v > EPS}


def add(*ms):
    out = {}
    for m in ms:
        for s, v in m.items():
            out[s] = out.get(s, 0.0) + float(v)
    return {k: v for k, v in out.items() if v > EPS}


def scale(m, f):
    return {k: v * f for k, v in m.items() if v * f > EPS}


def comp_str(m):
    n = sum(v for v in m.values() if v > EPS)
    return ",".join(f"{k}:{v / n:.16g}" for k, v in m.items() if v > EPS)


def elements(m, els=("C", "H", "O", "N", "Ar")):
    return {e: sum(float(v) * atoms(s, e) for s, v in m.items()) for e in els}


def mass_kg_s(m):
    return sum(v * mw(s) for s, v in m.items())


def H_kW(stream: Stream):
    """Absolute enthalpy flow [kW] (Cantera ideal gas, GRI-Mech 3.0 reference)."""
    n = stream.n
    if n <= EPS:
        return 0.0
    g = gas()
    g.TPX = stream.T_C + 273.15, stream.P_bar * 1e5, comp_str(stream.moles)
    return float(g.enthalpy_mole * n / 1e6)


def H_moles_T(m, T_C, P_bar=1.0):
    return H_kW(Stream(m, T_C, P_bar))


def o2_demand(m):
    d = 0.0
    for s, v in m.items():
        nu = atoms(s, "C") + atoms(s, "H") / 4.0 - atoms(s, "O") / 2.0
        if nu > 0:
            d += float(v) * nu
    return max(0.0, d)


def equilibrate(stream: Stream, constraint="TP") -> Stream:
    """TP (or HP) equilibrium with absolute molar flow recovered from elemental balances (V1.0.8 method)."""
    ain = elements(stream.moles)
    g = gas()
    g.TPX = stream.T_C + 273.15, stream.P_bar * 1e5, comp_str(stream.moles)
    g.equilibrate(constraint)
    x = {s: float(g.X[i]) for i, s in enumerate(g.species_names) if g.X[i] > 1e-16}
    cands = []
    for e, tot in ain.items():
        if tot <= EPS:
            continue
        per = sum(xi * atoms(s, e) for s, xi in x.items())
        if per > EPS:
            cands.append(tot / per)
    n_out = float(np.median(cands))
    return Stream({s: xi * n_out for s, xi in x.items() if xi * n_out > EPS}, float(g.T - 273.15), float(g.P / 1e5), stream.name)


def carbon_activity(stream: Stream) -> Dict[str, float]:
    """V1.0.8 carbon-activity metric (methane cracking, Boudouard, CO hydrogenation) on the equilibrated state."""
    eq = equilibrate(stream, "TP")
    x = eq.x(); T = eq.T_C + 273.15; P = eq.P_bar
    g = gas2(); g.TP = T, 1e5
    gr = graphite(); gr.TP = T, 1e5
    gRT = {s: float(g.standard_gibbs_RT[g.species_index(s)]) for s in ("CH4", "H2", "CO", "CO2", "H2O")}
    gC = float(gr.standard_gibbs_RT[0])
    p = {s: max(EPS, x.get(s, 0.0) * P) for s in gRT}
    clip = lambda v: float(np.clip(v, -700, 700))
    a1 = math.exp(clip(-(gC + 2 * gRT["H2"] - gRT["CH4"]))) * p["CH4"] / max(p["H2"] ** 2, EPS)
    a2 = math.exp(clip(-(gRT["CO2"] + gC - 2 * gRT["CO"]))) * p["CO"] ** 2 / max(p["CO2"], EPS)
    a3 = math.exp(clip(-(gC + gRT["H2O"] - gRT["CO"] - gRT["H2"]))) * p["CO"] * p["H2"] / max(p["H2O"], EPS)
    v = {"aC_methane_cracking": a1, "aC_boudouard": a2, "aC_CO_hydrogenation": a3}
    v["aC_max"] = max(v.values())
    return v


def E0_H2(T_K):
    g = gas2(); g.TP = T_K, 1e5
    mu = {s: g.standard_gibbs_RT[g.species_index(s)] * R * T_K for s in ("H2", "H2O", "O2")}
    return -(mu["H2O"] - mu["H2"] - 0.5 * mu["O2"]) / (2 * F)


TCRIT_WATER_C = 647.096 - 273.15        # CoolProp PropsSI('Tcrit', 'Water')


def psat_bar(T_C):
    from CoolProp.CoolProp import PropsSI
    return PropsSI("P", "T", T_C + 273.15, "Q", 0, "Water") / 1e5


def tsat_C(P_bar):
    from CoolProp.CoolProp import PropsSI
    return PropsSI("T", "P", P_bar * 1e5, "Q", 0, "Water") - 273.15


def h_liquid_water_kJ_mol_rel(T_C):
    """Liquid water enthalpy on the Cantera ideal-gas reference (V1.0.8 liquid_water_enthalpy_kW convention)."""
    from CoolProp.CoolProp import PropsSI
    g = gas2(); g.TPX = T_C + 273.15, 1e5, "H2O:1"
    h_gas = float(g.enthalpy_mole) / 1000.0          # J/mol
    h_l = PropsSI("H", "T", T_C + 273.15, "Q", 0, "Water"); h_v = PropsSI("H", "T", T_C + 273.15, "Q", 1, "Water")
    return (h_gas + (h_l - h_v) * mw("H2O")) / 1000.0     # kJ/mol


def condensing_profile(stream: Stream, T_hot_C, T_cold_C, P_bar=1.0, n=60):
    """Enthalpy-temperature profile of a (possibly condensing) gas stream cooled from T_hot to T_cold at P.
    Returns arrays T (descending) and cumulative heat released Q (kW, >= 0), plus liquid water at T_cold."""
    m = dict(stream.moles)
    nh2o = m.pop("H2O", 0.0)
    ndry = sum(m.values())
    Ts = np.linspace(T_hot_C, T_cold_C, n)
    Hs = []
    for T in Ts:
        # Amendment B (2026-12-15): branch at the true critical temperature of water (CoolProp Tcrit 647.096 K = 373.946 C);
        # the Gate-3 threshold 374 C left a 0.054 K window in which PropsSI(Q=0) raised. Results outside the window unchanged.
        ysat = min(0.95, psat_bar(T) / P_bar) if T < TCRIT_WATER_C else 1.0
        nvap_cap = ysat / max(1 - ysat, EPS) * ndry if ysat < 1 else nh2o
        nv = min(nh2o, nvap_cap); nl = nh2o - nv
        gm = dict(m)
        if nv > EPS:
            gm["H2O"] = nv
        h = H_kW(Stream(gm, T, P_bar)) if gm else 0.0
        if nl > EPS:
            h += nl * h_liquid_water_kJ_mol_rel(T)
        Hs.append(h)
    Hs = np.array(Hs)
    return Ts, Hs[0] - Hs, nl
