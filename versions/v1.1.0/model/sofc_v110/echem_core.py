"""SOFC electrochemistry for SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0 (vectorised).

Formulation (Gate 2 decisions 1-2):
  * reversible voltage: local H2/H2O Nernst of the locally equilibrated anode gas (equal to CO/CO2 at WGS equilibrium)
  * losses: KIT stationary model (Leonide 2010, Eqs. 4.5-4.24; exponents a, b, m, charge-transfer coefficients and
    activation energies as published in Table 12) with cell-level scale factors (s_ohm, s_an, s_cat, psi_an) that are
    calibrated on measured data only (S6), and an H2-equivalent anode diffusion term (pH2+pCO, pH2O+pCO2:
    CO assumed to shift inside the porous anode; needed for CO-rich, H2-poor reformates - Gate 2 evidence T01/CRUFF85)
  * equipotential 1-D lumping along the fuel-utilisation coordinate (cell1d logic, vectorised).
All arrays: states as (n_u, n_species) mole fractions in the fixed species order SP.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, replace, asdict
import numpy as np

R = 8.31446261815324
F = 96485.33212331002
P0 = 1.0133e5
SP = ("H2", "H2O", "CO", "CO2", "CH4", "N2", "AR", "O2")
LJ = {"H2": (2.827, 59.7), "H2O": (2.641, 809.1), "N2": (3.798, 71.4), "O2": (3.467, 106.7), "CO": (3.690, 91.7),
      "CO2": (3.941, 195.2), "CH4": (3.758, 148.6), "AR": (3.542, 93.3)}
MW = {"H2": 2.016, "H2O": 18.015, "N2": 28.014, "O2": 31.999, "CO": 28.010, "CO2": 44.010, "CH4": 16.043, "AR": 39.948}


@dataclass(frozen=True)
class CellParams:
    # published KIT values (Leonide 2010, Table 12)
    B_ohm: float = 4.1879e12
    E_ohm: float = 90.31e3
    a: float = -0.10
    b: float = 0.33
    m: float = 0.22
    gamma_an_per_K: float = 1.82527e6
    gamma_cat_per_K: float = 1.51556e8
    E_an: float = 105.04e3
    E_cat: float = 139.86e3
    alpha_an: float = 0.59
    alpha_cat: float = 0.65
    psi_cat: float = 0.022
    L_an: float = 1.0e-3
    L_cat: float = 45e-6
    r_pore: float = 600e-9
    # cell-level factors (1.0 / 0.13 = published cell). psi_an = 0.091 reproduces the published simulations (KIT-R)
    psi_an: float = 0.091
    s_ohm: float = 1.0
    s_an: float = 1.0
    s_cat: float = 1.0
    ASR_extra: float = 0.0        # ohm cm2 (stack contact / interconnect; production assumption, not cell data)
    h2_equivalent: bool = True


KIT_R = CellParams()


def _omega(Ts):
    A, B, C, D, E, Fc, G, H = 1.06036, 0.15610, 0.19300, 0.47635, 1.03587, 1.52996, 1.76474, 3.89411
    return A / Ts ** B + C / np.exp(D * Ts) + E / np.exp(Fc * Ts) + G / np.exp(H * Ts)


_DB = {}


def D_bin(i, j, T):
    key = (i, j, round(T, 3))
    if key not in _DB:
        si, ei = LJ[i]; sj, ej = LJ[j]
        sij, eij = 0.5 * (si + sj), math.sqrt(ei * ej)
        _DB[key] = 1.86e-3 * T ** 1.5 * math.sqrt(1 / MW[i] + 1 / MW[j]) / (sij ** 2 * float(_omega(T / eij))) * 1e-4
    return _DB[key]


def D_eff_states(sp, X, T, psi, r):
    """effective diffusivity of species sp for each state row of X (n_u, n_sp), total pressure 1 atm basis."""
    i = SP.index(sp)
    denom = np.zeros(X.shape[0])
    for k, s in enumerate(SP):
        if s == sp:
            continue
        denom += X[:, k] / D_bin(sp, s, T)
    Db = np.where(denom > 0, (1 - X[:, i]) / np.maximum(denom, 1e-30), D_bin(sp, "N2", T))
    Dk = 2.0 / 3.0 * r * math.sqrt(8 * R * T / (math.pi * MW[sp] * 1e-3))
    return psi / (1.0 / Db + 1.0 / Dk)


def eta_bv_vec(j, j0, alpha, T, n=2):
    """Invert Butler-Volmer for eta given j >= 0 (arrays broadcastable). Newton from the alpha=0.5 closed form."""
    f = n * F / (R * T)
    j = np.asarray(j, float); j0 = np.asarray(j0, float)
    eta = (2.0 / f) * np.arcsinh(j / (2.0 * j0))
    for _ in range(30):
        ea = np.exp(alpha * f * eta); ec = np.exp(-(1 - alpha) * f * eta)
        g = j0 * (ea - ec) - j
        dg = j0 * f * (alpha * ea + (1 - alpha) * ec)
        step = g / dg
        eta = np.maximum(eta - step, 0.0)
        if np.all(np.abs(step) < 1e-12):
            break
    return eta


def losses_grid(T, j_grid_A_cm2, X, pO2, p: CellParams = KIT_R, P_atm=1.0):
    """Total loss eta[k, i] for states X[k] and current densities j_grid[i] (A/cm2). Infinite beyond diffusion limit.
    Partial pressures in atm (P_atm total). Returns (eta_total, parts dict)."""
    jg = np.asarray(j_grid_A_cm2, float)[None, :] * 1e4      # A/m2
    pH2 = np.maximum(X[:, SP.index("H2")] * P_atm, 1e-12)[:, None]
    pH2O = np.maximum(X[:, SP.index("H2O")] * P_atm, 1e-12)[:, None]
    if p.h2_equivalent:
        pH2e = pH2 + (X[:, SP.index("CO")] * P_atm)[:, None]
        pH2Oe = pH2O + (X[:, SP.index("CO2")] * P_atm)[:, None]
    else:
        pH2e, pH2Oe = pH2, pH2O
    Rohm = p.s_ohm * T / p.B_ohm * math.exp(p.E_ohm / (R * T)) + p.ASR_extra * 1e-4      # ohm m2
    e_ohm = jg * Rohm
    j0a = p.s_an * p.gamma_an_per_K * T * (pH2 / P_atm) ** p.a * (pH2O / P_atm) ** p.b * math.exp(-p.E_an / (R * T))
    j0c = p.s_cat * p.gamma_cat_per_K * T * (pO2 / P_atm) ** p.m * math.exp(-p.E_cat / (R * T))
    e_an = eta_bv_vec(np.broadcast_to(jg, (X.shape[0], jg.shape[1])), np.broadcast_to(j0a, (X.shape[0], jg.shape[1])), p.alpha_an, T)
    e_cat = eta_bv_vec(jg, j0c, p.alpha_cat, T)
    DH2 = D_eff_states("H2", X, T, p.psi_an, p.r_pore)[:, None]
    DH2O = D_eff_states("H2O", X, T, p.psi_an, p.r_pore)[:, None]
    Xc = np.zeros((1, len(SP))); Xc[0, SP.index("O2")] = pO2 / P_atm; Xc[0, SP.index("N2")] = 1 - pO2 / P_atm
    DO2 = float(D_eff_states("O2", Xc, T, p.psi_cat, p.r_pore)[0])
    pH2_t = pH2e - R * T * p.L_an * jg / (2 * F * DH2 * P0)
    pH2O_t = pH2Oe + R * T * p.L_an * jg / (2 * F * DH2O * P0)
    pO2_t = P_atm - (P_atm - pO2) * np.exp(R * T * p.L_cat * jg / (4 * F * DO2 * P0 * P_atm))
    with np.errstate(divide="ignore", invalid="ignore"):
        e_ca = np.where(pH2_t > 0, R * T / (2 * F) * np.log(pH2O_t * pH2e / (pH2Oe * np.maximum(pH2_t, 1e-300))), np.inf)
        e_cc = np.where(pO2_t > 0, R * T / (4 * F) * np.log(pO2 / np.maximum(pO2_t, 1e-300)), np.inf)
    eta = e_ohm + e_an + e_cat + e_ca + e_cc
    return eta, dict(ohm=e_ohm, act_an=e_an, act_cat=np.broadcast_to(e_cat, eta.shape), conc_an=e_ca,
                     conc_cat=np.broadcast_to(e_cc, eta.shape))


def nernst_states(T, X, pO2_bar, P_bar, E0):
    pH2 = np.maximum(X[:, SP.index("H2")], 1e-300) * P_bar
    pH2O = np.maximum(X[:, SP.index("H2O")], 1e-300) * P_bar
    return E0 + R * T / (2 * F) * np.log(pH2 * math.sqrt(pO2_bar) / pH2O)


def equipotential(us, E_u, eta_tab, j_grid, j_avg):
    """Common voltage V for an equipotential cell. eta_tab[k, i] = loss at j_grid[i] for state k."""
    eta_m = np.maximum.accumulate(np.where(np.isfinite(eta_tab), eta_tab, 1e3), axis=1)
    def jl(V):
        dE = E_u - V
        out = np.empty(len(us))
        for k in range(len(us)):
            if dE[k] <= 0:
                out[k] = 0.0
            elif dE[k] >= eta_m[k, -1]:
                out[k] = j_grid[-1]
            else:
                out[k] = np.interp(dE[k], eta_m[k], j_grid)
        return out
    def mean_j(V):
        x = jl(V)
        if np.any(x <= 0):
            return 0.0
        return x[0] if us[-1] <= 0 else us[-1] / np.trapezoid(1.0 / x, us)
    lo, hi = float(E_u.min()) - 2.0, float(E_u.min()) - 1e-9
    if mean_j(lo) < j_avg:
        return float("nan"), None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if mean_j(mid) > j_avg:
            lo = mid
        else:
            hi = mid
    V = 0.5 * (lo + hi)
    return V, jl(V)
