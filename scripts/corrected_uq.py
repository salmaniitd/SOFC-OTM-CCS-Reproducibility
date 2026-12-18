#!/usr/bin/env python3
"""Corrected-economics re-assembly of an archived uncertainty/sensitivity analysis (Morris, Sobol, Monte Carlo).

Nothing is re-simulated. The archived sampling matrix (S14_samples.csv: unit-hypercube rows u_*, same seeds), the archived plant
caches (S14_physics_<design>.csv: capture plant and fixed reference for every sample) and the frozen econ.economics are reused.
Only two economic inputs change:
  * the OTM installed-cost convention (Installed_cost_multiplier override: ORIGINAL = model default 1.34, I1 = 1.00,
    I2 = 1.34 x 1.10 / 1.35);
  * the upper bound of the triangular OTM membrane-cost range (1900 -> currency-corrected value). The membrane-cost column is
    recomputed from the archived u_OTM_membrane_cost with the same inverse CDF as model/s14_uq.py (no new sampling).
Every economic response is therefore evaluated on exactly the physics of the same sample. model/s14_uq.py assemble() is called
unchanged (Morris: SALib num_levels 4, seed 1; Sobol: first/total order, 500 bootstrap resamples, seed 1; MC percentiles; ranking),
with econ.economics wrapped to add the installation override. The source folder is never written to.

This is the repository copy of the post-processing step that produced the *_FINAL_I1_USD results.
Usage:
  python scripts/corrected_uq.py --src SRC_DIR --out OUT_DIR --mult ORIGINAL|I1|I2 --mem-hi VALUE [--check-against DIR]
  (final results: --mult I1 --mem-hi 2170.17260700386, i.e. 1900 EUR/m2 x 1.1421961089 USD/EUR, ECB 2020 annual average)
"""
from __future__ import annotations
import argparse, json, os, shutil, sys, time
from argparse import Namespace
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "model"))
import s14_uq as S14   # noqa: E402  (frozen-model UQ driver)

M_OTM, EPC, CONT = 1.34, 0.25, 0.10
MULT = {"ORIGINAL": None, "I1": 1.0, "I2": M_OTM * (1 + CONT) / (1 + EPC + CONT)}


class ECWrap:
    def __init__(self, ec, override):
        self._ec, self._ov = ec, override

    def __getattr__(self, k):
        return getattr(self._ec, k)

    def economics(self, data, rec, eo=None):
        e = dict(eo or {})
        e.update(self._ov)
        return self._ec.economics(data, rec, e)


def reassemble(src, out, mult, mem_hi, check=None, quiet=False):
    src, out = Path(src), Path(out)
    assert src.resolve() != out.resolve(), "refusing to write into the source folder"
    out.mkdir(parents=True, exist_ok=True)
    LOG = dict(started=time.strftime("%Y-%m-%d %H:%M:%S"), src=src.name, mult=mult, mult_value=MULT[mult], mem_hi=mem_hi)
    shutil.copy2(src / "S14_designs.csv", out / "S14_designs.csv")
    shutil.copy2(src / "S14_plan.json", out / "S14_plan.json")
    T = pd.read_csv(src / "S14_parameters.csv")
    r = T.name == "OTM_membrane_cost"; lo, mode, hi0 = (float(T.loc[r, c].iloc[0]) for c in ("lo", "mode", "hi"))
    LOG["membrane_range_source"] = [lo, mode, hi0]
    T.loc[r, "hi"] = mem_hi
    if mem_hi != hi0:
        T.loc[r, "source"] = T.loc[r, "source"].astype(str) + f"; upper bound currency-corrected {hi0:g} EUR/m2 -> {mem_hi:.4f} USD/m2"
    T.to_csv(out / "S14_parameters.csv", index=False)
    S = pd.read_csv(src / "S14_samples.csv", low_memory=False)
    m = S.u_OTM_membrane_cost.notna() if "u_OTM_membrane_cost" in S else pd.Series(False, index=S.index)
    if m.any():
        old = S.loc[m, "OTM_membrane_cost"].values.astype(float)
        rep = S14.tri_ppf(S.loc[m, "u_OTM_membrane_cost"].values, lo, mode, hi0)
        LOG["inverse_cdf_reproduces_archived_values_max_abs"] = float(np.max(np.abs(rep - old)))
        assert LOG["inverse_cdf_reproduces_archived_values_max_abs"] < 1e-9
        S.loc[m, "OTM_membrane_cost"] = S14.tri_ppf(S.loc[m, "u_OTM_membrane_cost"].values, lo, mode, mem_hi)
        LOG["membrane_cost_rows"] = int(m.sum()); LOG["membrane_cost_max_after"] = float(S.loc[m, "OTM_membrane_cost"].max())
    S.to_csv(out / "S14_samples.csv", index=False)
    for f in sorted(src.glob("S14_physics_*.csv")):   # hard link (no copy, no modification); fallback copy
        g = out / f.name
        if not g.exists():
            try:
                os.link(f, g)
            except OSError:
                shutil.copy2(f, g)
    LOG["physics_caches"] = [f.name for f in sorted(out.glob("S14_physics_*.csv"))]
    ov = {} if MULT[mult] is None else {"Installed_cost_multiplier": MULT[mult]}
    orig_ctx = S14.RC.ctx

    def ctx():
        data, PL, EC = orig_ctx()
        return data, PL, (ECWrap(EC, ov) if ov else EC)
    S14.RC.ctx = ctx
    t0 = time.time()
    try:
        if quiet:
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                S14.assemble(Namespace(out=str(out)))
        else:
            S14.assemble(Namespace(out=str(out)))
    finally:
        S14.RC.ctx = orig_ctx
    LOG["assemble_s"] = round(time.time() - t0, 1)
    if check:
        C = Path(check); chk = {}
        for fn, keys in (("S14_MC_summary.csv", ["design_id"]), ("S14_Morris.csv", ["design_id", "output", "param"]),
                         ("S14_Sobol.csv", ["design_id", "output", "param"]), ("S14_ranking_robustness.csv", ["subset", "Arch", "metric", "item", "kind"])):
            ex, ey = (out / fn).stat().st_size <= 2, (C / fn).stat().st_size <= 2
            if ex or ey:   # MC-only analyses write empty Morris/Sobol files
                assert ex and ey, f"{fn}: empty in one folder only"
                chk[fn] = "empty in both (not computed)"; continue
            x = pd.read_csv(out / fn).set_index(keys); y = pd.read_csv(C / fn).set_index(keys)
            assert x.index.sort_values().equals(y.index.sort_values()), fn
            y = y.loc[x.index]; num = [c for c in x.columns if c in y.columns and pd.api.types.is_numeric_dtype(x[c])]
            d = (x[num] - y[num]).abs().where(~(x[num].isna() & y[num].isna()), 0.0)
            chk[fn] = float(np.nanmax(d.values)) if d.size else 0.0
        LOG["max_abs_diff_vs_check"] = chk
    LOG["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    json.dump(LOG, open(out / "assembly_log.json", "w"), indent=1)
    return LOG


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--mult", required=True, choices=list(MULT)); ap.add_argument("--mem-hi", dest="mem_hi", type=float, required=True)
    ap.add_argument("--check-against", dest="check")
    a = ap.parse_args()
    LOG = reassemble(a.src, a.out, a.mult, a.mem_hi, a.check)
    print(json.dumps({k: v for k, v in LOG.items() if k != "physics_caches"}, indent=1))


if __name__ == "__main__":
    main()
