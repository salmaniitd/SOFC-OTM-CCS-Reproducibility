"""Temperature-interval heat cascade (problem-table algorithm) for non-linear stream data.

Each stream is a list of (T_C, cumulative_heat_kW) points describing its enthalpy-temperature profile (heat
released by hot streams, absorbed by cold streams; isothermal duties as two points at the same T with the duty
spread over a 0.01 K band). Hot streams are shifted down and cold streams up by dTmin/2 (Linnhoff convention).
The cascade gives the minimum hot utility QH_min, minimum cold utility QC_min and the pinch (shifted) temperature;
composite curves and the grand composite curve are returned as arrays for plotting.

This is a heat-recovery TARGET (thermodynamic feasibility of the matches), not an exchanger-network design.
"""
from __future__ import annotations
import numpy as np

EPS_ISO = 0.01   # K band for isothermal duties


class Stream:
    def __init__(self, name, kind, T_pts, H_pts):
        """kind: 'hot' or 'cold'. T_pts and H_pts: temperature (C) and cumulative duty (kW, >= 0) along the stream,
        ordered from supply to target. For hot streams T decreases, for cold streams T increases."""
        self.name, self.kind = name, kind
        T = np.asarray(T_pts, float); H = np.asarray(H_pts, float)
        if kind == "hot" and T[0] < T[-1]:
            raise ValueError(f"hot stream {name} must cool down")
        if kind == "cold" and T[0] > T[-1]:
            raise ValueError(f"cold stream {name} must heat up")
        self.T, self.H = T, H
        self.duty = float(H[-1] - H[0])

    def heat_between(self, Ta, Tb):
        """Heat exchanged by this stream within the actual-temperature band [Ta, Tb] (Ta < Tb)."""
        T, H = self.T, self.H
        if self.kind == "hot":
            T, H = T[::-1], H[-1] - H[::-1]       # increasing T, heat measured from the cold end
        # cumulative heat as a function of increasing temperature
        Hlo = np.interp(Ta, T, H, left=0.0, right=H[-1])
        Hhi = np.interp(Tb, T, H, left=0.0, right=H[-1])
        return max(0.0, Hhi - Hlo)


def sensible_stream(name, kind, T_supply, T_target, H_of_T, n=40):
    """Build a stream from an enthalpy function H_of_T(T_C) [kW absolute]; duty = |H(Ts)-H(Tt)|."""
    Ts = np.linspace(T_supply, T_target, n)
    Hs = np.array([H_of_T(t) for t in Ts])
    cum = np.abs(Hs - Hs[0])
    return Stream(name, kind, Ts, cum)


def isothermal_stream(name, kind, T, duty):
    if kind == "hot":
        return Stream(name, kind, [T + EPS_ISO / 2, T - EPS_ISO / 2], [0.0, duty])
    return Stream(name, kind, [T - EPS_ISO / 2, T + EPS_ISO / 2], [0.0, duty])


def cascade(streams, dTmin):
    """Problem-table algorithm. Returns dict with QH_min, QC_min, T_pinch_shifted, GCC arrays and interval table."""
    hot = [s for s in streams if s.kind == "hot" and s.duty > 1e-12]
    cold = [s for s in streams if s.kind == "cold" and s.duty > 1e-12]
    bounds = set()
    for s in hot:
        bounds.update((s.T - dTmin / 2).tolist())
    for s in cold:
        bounds.update((s.T + dTmin / 2).tolist())
    Ts = np.array(sorted(bounds, reverse=True))
    if len(Ts) < 2:
        return dict(QH_min=0.0, QC_min=0.0, T_pinch_shifted=np.nan, intervals=[], gcc_T=Ts, gcc_Q=np.zeros_like(Ts))
    surplus = []
    for Thi, Tlo in zip(Ts[:-1], Ts[1:]):
        qh = sum(s.heat_between(Tlo + dTmin / 2, Thi + dTmin / 2) for s in hot)
        qc = sum(s.heat_between(Tlo - dTmin / 2, Thi - dTmin / 2) for s in cold)
        surplus.append(qh - qc)
    surplus = np.array(surplus)
    cum = np.concatenate([[0.0], np.cumsum(surplus)])
    QH = max(0.0, -cum.min())
    gcc = cum + QH
    QC = gcc[-1]
    ip = int(np.argmin(gcc))
    return dict(QH_min=float(QH), QC_min=float(QC), T_pinch_shifted=float(Ts[ip]), gcc_T=Ts, gcc_Q=gcc,
                interval_surplus=surplus, total_hot=float(sum(s.duty for s in hot)), total_cold=float(sum(s.duty for s in cold)),
                max_recovery=float(sum(s.duty for s in cold) - QH))


def composite(streams, kind):
    """Composite curve (actual temperatures): arrays (Q cumulative from the cold end, T)."""
    ss = [s for s in streams if s.kind == kind and s.duty > 1e-12]
    if not ss:
        return np.array([0.0]), np.array([np.nan])
    Ts = np.array(sorted(set(np.concatenate([s.T for s in ss]))))
    Q = [0.0]
    for Ta, Tb in zip(Ts[:-1], Ts[1:]):
        Q.append(Q[-1] + sum(s.heat_between(Ta, Tb) for s in ss))
    return np.array(Q), Ts
