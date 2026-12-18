"""OTM interface for V1.1.0: unmodified upstream OMR (Bittner et al. 2023, pinned bfab7f2) + LSF50 sigma(T) + area solver.

sigma(T): the 900 C fitted ambipolar conductivity (11.2 S/m, Bittner) is scaled with the measured LSF50 oxygen-ion
conductivity of Bahteeva et al. (2004, J Solid State Electrochem, Table 3, x = 0.5): 0.150/0.205/0.275/0.366/0.462 S/cm
at 750/800/850/900/950 C (log-linear in 1/T). Gate 2 decision 6. Set sigma_mode='constant' to reproduce V1.0.8.

Area solver: monotone root of N_O2(A) = target in log(A): coarse log scan for a converged bracket, then Brent
(xtol 1e-7 in ln A). Non-converged OMR evaluations are skipped exactly as in V1.0.8. Returned area satisfies
N_O2 >= target within 1e-6 relative.
"""
from __future__ import annotations
import math
import numpy as np
from .thermo import Stream, comp_str, EPS

_T_TAB = np.array([750, 800, 850, 900, 950.0]) + 273.15
_S_TAB = np.array([0.150, 0.205, 0.275, 0.366, 0.462])
SIGMA_FIT_900 = 11.2


def sigma_LSF(T_C, mode="bahteeva"):
    if mode == "constant":
        return SIGMA_FIT_900
    x = 1.0 / (T_C + 273.15)
    si = float(np.exp(np.interp(x, (1.0 / _T_TAB)[::-1], np.log(_S_TAB)[::-1])))
    s900 = float(np.exp(np.interp(1 / 1173.15, (1.0 / _T_TAB)[::-1], np.log(_S_TAB)[::-1])))
    if T_C < 750 or T_C > 950:      # Arrhenius extrapolation with Ei = 0.70 eV outside the measured range
        si = 0.366 * math.exp(-0.70 / 8.617333e-5 * (x - 1 / 1173.15))
    return SIGMA_FIT_900 * si / s900


def omr_call(Simulate_OMR, T_C, feed: Stream, sweep: Stream, A_m2, sigma, L_um, Lc_um, Pf_bar, Ps_bar):
    r = Simulate_OMR(float(T_C), float(feed.n * 60.0), comp_str(feed.moles), float(Pf_bar * 1e5),
                     float(sweep.n * 60.0), comp_str(sweep.moles), float(Ps_bar * 1e5), float(A_m2) * 1e4,
                     float(sigma), float(L_um), float(Lc_um))
    N_f, x_f, p_o2_f, N_s, x_s, p_o2_s, N_o2, dH, x_comp, conv = r
    xc = list(x_comp); xf = np.asarray(x_f[0], float); xs = np.asarray(x_s[0], float)
    nf = float(np.asarray(N_f).reshape(-1)[0]) / 60.0; ns = float(np.asarray(N_s).reshape(-1)[0]) / 60.0
    return dict(feed_out=Stream({s: nf * float(xf[i]) for i, s in enumerate(xc) if xf[i] > 1e-16}, T_C, Pf_bar, "retentate"),
                sweep_out=Stream({s: ns * float(xs[i]) for i, s in enumerate(xc) if xs[i] > 1e-16}, T_C, Ps_bar, "sweep_out"),
                pO2_feed_Pa=float(np.asarray(p_o2_f).reshape(-1)[0]), pO2_sweep_Pa=float(np.asarray(p_o2_s).reshape(-1)[0]),
                N_O2=float(np.asarray(N_o2).reshape(-1)[0]) / 60.0, dH_kW=float(np.asarray(dH).reshape(-1)[0]) / 1000.0,
                conv=int(round(float(np.asarray(conv).reshape(-1)[0]))), area_m2=float(A_m2))


def size_area(Simulate_OMR, target, T_C, feed, sweep, sigma, L_um, Lc_um, Pf_bar, Ps_bar, A_lo=1e-4, A_hi=1e4):
    import contextlib, io
    cache = {}
    def ev(A):
        k = round(math.log(A), 12)
        if k in cache:
            return cache[k]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                r = omr_call(Simulate_OMR, T_C, feed, sweep, A, sigma, L_um, Lc_um, Pf_bar, Ps_bar)
            if r["conv"] != 1 or not math.isfinite(r["N_O2"]) or r["N_O2"] < 0:
                r = None
        except Exception:
            r = None
        cache[k] = r
        return r
    target = max(0.0, float(target))
    grid = np.logspace(math.log10(A_lo), math.log10(A_hi), 15)
    conv_pts = [(A, ev(A)) for A in grid]
    conv_pts = [(A, r) for A, r in conv_pts if r is not None]
    if not conv_pts:
        raise RuntimeError("OMR: no converged area evaluations")
    up = next((i for i, (A, r) in enumerate(conv_pts) if r["N_O2"] >= target), None)
    if up is None:
        raise RuntimeError(f"OMR: O2 target {target:.4g} mol/s not reachable with A <= {A_hi:g} m2")
    if up == 0:
        res = dict(conv_pts[0][1]); res["solver"] = "EDGE"; res["n_evals"] = len(cache); return res
    a, b = math.log(conv_pts[up - 1][0]), math.log(conv_pts[up][0])
    fa, fb = conv_pts[up - 1][1]["N_O2"] - target, conv_pts[up][1]["N_O2"] - target
    best_hi = conv_pts[up]
    # Brent-Dekker on ln(A) with fallback bisection when an interior call does not converge
    c, fc = a, fa; d = e = b - a
    for _ in range(100):
        if fb * fc > 0:
            c, fc = a, fa; d = e = b - a
        if abs(fc) < abs(fb):
            a, b, c = b, c, b; fa, fb, fc = fb, fc, fb
        tol = 2 * 1e-16 * abs(b) + 0.5e-7
        m = 0.5 * (c - b)
        if abs(m) <= tol or fb == 0:
            break
        if abs(e) >= tol and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:
                p_, q_ = 2 * m * s, 1 - s
            else:
                q0, r0 = fa / fc, fb / fc
                p_ = s * (2 * m * q0 * (q0 - r0) - (b - a) * (r0 - 1)); q_ = (q0 - 1) * (r0 - 1) * (s - 1)
            if p_ > 0:
                q_ = -q_
            p_ = abs(p_)
            if 2 * p_ < min(3 * m * q_ - abs(tol * q_), abs(e * q_)):
                e, d = d, p_ / q_
            else:
                d = m; e = m
        else:
            d = m; e = m
        a, fa = b, fb
        b = b + (d if abs(d) > tol else (tol if m > 0 else -tol))
        r = ev(math.exp(b))
        if r is None:                      # non-converged interior point: bisect the converged bracket instead
            b = 0.5 * (a + c); r = ev(math.exp(b))
            if r is None:
                break
        fb = r["N_O2"] - target
        if fb >= 0 and math.exp(b) < best_hi[0]:
            best_hi = (math.exp(b), r)
    # return the smallest converged area meeting the target (conservative, like V1.0.8)
    A_root = math.exp(b)
    rb = ev(A_root)
    if rb is not None and rb["N_O2"] >= target * (1 - 1e-6):
        res = dict(rb)
    else:
        res = dict(best_hi[1])
    res["solver"] = "BRENT_LOGA"; res["n_evals"] = len(cache)
    return res
