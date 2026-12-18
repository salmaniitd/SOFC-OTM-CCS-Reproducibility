"""S14 global sensitivity and uncertainty analysis for V1.1.0 design points (Morris, Sobol/Saltelli, Monte Carlo, ranking).

Design points are fixed (e.g. Pareto knees); each sample re-simulates the capture plant AND the fixed no-capture reference
plant of the same fuel with the same physical parameters, then evaluates economics with the same economic parameters
(CCA consistent with driver revision A). Physics and economics are separated: a plant simulation is cached per unique
physical-parameter vector, economic parameters only re-run econ.economics(). Saltelli/Morris rows that differ only in an
economic parameter therefore reuse the cached plant result (exact, not an approximation).

Parameter ranges: V8 workbook sheets 10_Uncertainty_Ranges / 29_OTM_Uncertainty (same source as V1.0.8 UQ) and the S6
calibration (cell scale factors: envelope of Gauss-Newton 95 % CI and grouped hold-out folds; the dilute-H2 fold value of
s_cat = 20 is a bound hit, i.e. unidentified, and is excluded). ASR_extra 0-0.25 ohm cm2 (uniform; cross-cell evidence S16, widened from the Gate-3 assumption 0-0.1) and pinch
dT_min 10-30 K (engineering assumption). OTM conductivity uncertainty is
applied through the effective thickness L/f (Wagner flux in the pinned OMR depends on sigma/(L+2Lc) only; Lc = 0).

Modes
  prepare   --designs designs.csv --out OUT [--n-mc 512 --morris-r 20 --sobol-n 256 --seed 2026]
  physics   --out OUT --design-id ID [--workers N] [--part K --nparts N]
            (resumable; plant simulations for one design; --nparts N > 1 runs only the K-th of N disjoint slices of the
             design's unique physics vectors, sorted by phys_key, so N jobs can share one design; merge the caches)
  assemble  --out OUT                                     (economics on cached physics + Morris/Sobol/MC/ranking)
"""
from __future__ import annotations
import argparse, hashlib, json, os, sys, time, traceback
from dataclasses import replace, fields
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(k, "1")
import numpy as np
import pandas as pd
import run_campaign as RC

PHYS_COMMON = ["s_ohm", "s_an", "s_cat", "psi_an", "ASR_extra", "dTmin_K", "eta_is", "eta_burner", "T_cond_C",
               "P_CO2_final_bar", "dp_cathode_bar"]
ECON_COMMON = ["Stack_CAPEX", "Stack_lifetime_h", "Reformer_CAPEX", "BOP_CAPEX", "Discount_Rate", "Capacity_Factor"]
ALL_PARAMS = PHYS_COMMON + ["biogas_ch4_fraction", "w_ASU_kWh_kgO2", "eta_vac", "sigma_LSF_S_m", "L_tol"] + ECON_COMMON + \
             ["price_Methane", "price_Biogas", "price_Propane", "OTM_membrane_cost", "OTM_membrane_lifetime"]
PHYS_ALL = PHYS_COMMON + ["biogas_ch4_fraction", "w_ASU_kWh_kgO2", "eta_vac", "sigma_LSF_S_m", "L_tol"]


def tri_ppf(u, a, c, b):
    u = np.asarray(u, float)
    if b - a <= 0:
        return np.full_like(u, c)
    fc = (c - a) / (b - a)
    return np.where(u < fc, a + np.sqrt(u * (b - a) * (c - a)), b - np.sqrt((1 - u) * (b - a) * (b - c)))


def param_table():
    data, PL, EC = RC.ctx()
    u, ou = data.uncertainty, data.otm_uncertainty
    cal = json.load(open(HERE / "sofc_v110" / "production_cell_params.json"))
    rows = []

    def add(name, kind, dist, lo, mode, hi, source, applies="both", fuel="all"):
        rows.append(dict(name=name, kind=kind, dist=dist, lo=float(lo), mode=float(mode), hi=float(hi), source=source,
                         applies=applies, fuel=fuel))

    for p in ("s_ohm", "s_an", "s_cat", "psi_an"):
        base = float(cal["params"][p]); ci = cal["gauss_newton_95CI"][p]
        folds = [float(v[p]) for k, v in cal["fold_params"].items() if not (p == "s_cat" and v[p] > 19.9)]
        lo = min([ci["lo95"]] + folds) if p != "psi_an" else min(folds)
        hi = max([ci["hi95"]] + folds) if p != "psi_an" else max(folds)
        add(p, "phys", "tri", lo, base, hi, "S6 calibration: envelope of GN 95% CI and grouped hold-out folds"
            + ("; dilute-H2 fold bound hit (20) excluded" if p == "s_cat" else ""))
    add("ASR_extra", "phys", "uniform", 0.0, 0.0, 0.25, "cross-cell evidence (S16, 2026-12-15): with the measured EIS ohmic resistance substituted, "
        "the frozen formulations over-predict the Hoeber 80 cm2 ASC voltage by +22 to +61 mV at 0.12-0.36 A/cm2 (V1.1.0 +51 mV, "
        "about 0.25 ohm cm2); range widened from the Gate-3 assumption 0-0.10")
    add("dTmin_K", "phys", "tri", 10.0, 20.0, 30.0, "engineering assumption (pinch approach temperature)")
    W = lambda key: (float(u[key]["Low"]), float(u[key]["Base"]), float(u[key]["High"]), "tri" if "tri" in str(u[key]["Distribution"]).lower() else "uniform")
    for name, key in [("eta_is", "compressor_isentropic_efficiency"), ("eta_burner", "external_heat_fuel_efficiency"),
                      ("T_cond_C", "condenser_temperature_C"), ("P_CO2_final_bar", "CO2_final_pressure_bar"),
                      ("dp_cathode_bar", "pressure_drop_fraction")]:
        lo, b, hi, d = W(key)
        add(name, "phys", d, lo, b, hi, f"V8 workbook 10_Uncertainty_Ranges: {key}" + (" (read as bar)" if name == "dp_cathode_bar" else ""))
    lo, b, hi, d = W("biogas_CH4_fraction"); add("biogas_ch4_fraction", "phys", d, lo, b, hi, "V8 10_Uncertainty_Ranges: biogas_CH4_fraction", fuel="Biogas")
    lo, b, hi, d = W("oxygen_specific_energy"); add("w_ASU_kWh_kgO2", "phys", d, lo, b, hi, "V8 10_Uncertainty_Ranges: oxygen_specific_energy", applies="EXT")
    O = lambda key: (float(ou[key]["Low"]), float(ou[key]["Base"]), float(ou[key]["High"]), "tri" if "tri" in str(ou[key]["Distribution"]).lower() else "uniform")
    lo, b, hi, d = O("vacuum_efficiency"); add("eta_vac", "phys", d, lo, b, hi, "V8 29_OTM_Uncertainty: vacuum_efficiency", applies="OTM")
    lo, b, hi, d = O("LSF_sigma_amb_S_m"); add("sigma_LSF_S_m", "phys", d, lo, b, hi, "V8 29_OTM_Uncertainty: LSF_sigma_amb_S_m (applied as L/f)", applies="OTM")
    lo, b, hi, d = O("membrane_thickness_tolerance_fraction"); add("L_tol", "phys", d, lo, b, hi, "V8 29_OTM_Uncertainty: membrane_thickness_tolerance_fraction", applies="OTM")
    for name, key in [("Stack_CAPEX", "stack_CAPEX"), ("Stack_lifetime_h", "stack_lifetime"), ("Reformer_CAPEX", "reformer_CAPEX"),
                      ("BOP_CAPEX", "BOP_CAPEX"), ("Discount_Rate", "discount_rate"), ("Capacity_Factor", "capacity_factor")]:
        lo, b, hi, d = W(key); add(name, "econ", d, lo, b, hi, f"V8 10_Uncertainty_Ranges: {key}")
    for f in ("Methane", "Biogas", "Propane"):
        lo, b, hi, d = W(f"{f.lower()}_fuelprice"); add(f"price_{f}", "econ", d, lo, b, hi, f"V8 10_Uncertainty_Ranges: {f.lower()}_fuelprice", fuel=f)
    lo, b, hi, d = O("OTM_membrane_cost_USD_m2"); add("OTM_membrane_cost", "econ", d, lo, b, hi, "V8 29_OTM_Uncertainty: OTM_membrane_cost_USD_m2", applies="OTM")
    lo, b, hi, d = O("OTM_membrane_lifetime_y"); add("OTM_membrane_lifetime", "econ", d, lo, b, hi, "V8 29_OTM_Uncertainty: OTM_membrane_lifetime_y", applies="OTM")
    t = pd.DataFrame(rows).set_index("name").loc[ALL_PARAMS].reset_index()
    return t


def design_params(t, fuel, arch):
    m = ((t.applies == "both") | (t.applies == arch)) & ((t.fuel == "all") | (t.fuel == fuel))
    return t[m].name.tolist()


def to_physical(U, names, t):
    T = t.set_index("name")
    X = np.empty_like(U, dtype=float)
    for j, n in enumerate(names):
        r = T.loc[n]
        X[:, j] = tri_ppf(U[:, j], r.lo, r["mode"], r.hi) if r.dist == "tri" else r.lo + U[:, j] * (r.hi - r.lo)
    return X


def phys_key(design_id, phys):
    s = design_id + "|" + "|".join(f"{k}={phys[k]:.12g}" for k in sorted(phys))
    return hashlib.sha1(s.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ prepare
def prepare(a):
    from scipy.stats import qmc
    from SALib.sample import morris as morris_s, sobol as sobol_s
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t = param_table(); t.to_csv(out / "S14_parameters.csv", index=False)
    des = pd.read_csv(a.designs); des.to_csv(out / "S14_designs.csv", index=False)
    lhs = qmc.LatinHypercube(d=len(ALL_PARAMS), seed=a.seed).random(a.n_mc)
    rows = []
    for _, d in des.iterrows():
        names = design_params(t, d.Fuel, d.Arch)
        prob = {"num_vars": len(names), "names": names, "bounds": [[0.0, 1.0]] * len(names)}
        blocks = {"MC": lhs[:, [ALL_PARAMS.index(n) for n in names]]}
        if a.morris_r > 0:
            blocks["MORRIS"] = morris_s.sample(prob, N=a.morris_r, num_levels=4, seed=a.seed)
        if a.sobol_n > 0:
            blocks["SOBOL"] = sobol_s.sample(prob, a.sobol_n, calc_second_order=False, scramble=True, seed=a.seed)
        for an, U in blocks.items():
            U = np.clip(U, 0.0, 1.0)
            X = to_physical(U, names, t)
            df = pd.DataFrame(X, columns=names)
            for j, n in enumerate(names):
                df[f"u_{n}"] = U[:, j]
            df.insert(0, "row", np.arange(len(df))); df.insert(0, "analysis", an)
            df.insert(0, "design_id", d.design_id)
            rows.append(df)
    S = pd.concat(rows, ignore_index=True)
    keys = []
    for _, r in S.iterrows():
        phys = {n: r[n] for n in PHYS_ALL if n in r.index and pd.notna(r[n])}
        keys.append(phys_key(r.design_id, phys))
    S["phys_key"] = keys
    S.to_csv(out / "S14_samples.csv", index=False)
    plan = dict(n_mc=a.n_mc, morris_r=a.morris_r, morris_levels=4, sobol_n=a.sobol_n, seed=a.seed, version=RC.VERSION, driver_rev=RC.DRIVER_REV,
                unique_physics={d: int(S[S.design_id == d].phys_key.nunique()) for d in des.design_id},
                rows={d: int((S.design_id == d).sum()) for d in des.design_id})
    json.dump(plan, open(out / "S14_plan.json", "w"), indent=2)
    print(json.dumps(plan, indent=1))


# ------------------------------------------------------------------ physics
def _sim_phys(task):
    d, phys, key = task
    data, PL, EC = RC.ctx()
    t0 = time.time()
    rec = {"phys_key": key, "design_id": d["design_id"], **{f"p_{k}": v for k, v in phys.items()}}
    try:
        from sofc_v110 import echem as ECH
        cell = replace(ECH.PRODUCTION, **{k: float(phys[k]) for k in ("s_ohm", "s_an", "s_cat", "psi_an", "ASR_extra") if k in phys})
        common = {k: float(phys[k]) for k in ("dTmin_K", "eta_is", "eta_burner", "T_cond_C", "P_CO2_final_bar", "dp_cathode_bar",
                                               "biogas_ch4_fraction") if k in phys}
        Ldef = PL.Inputs.__dataclass_fields__["L_um"].default
        cap_kw = dict(d["x"]); cap_kw.update(common); cap_kw["cell"] = cell
        if "w_ASU_kWh_kgO2" in phys:
            cap_kw["w_ASU_kWh_kgO2"] = float(phys["w_ASU_kWh_kgO2"])
        if "eta_vac" in phys:
            cap_kw["eta_vac"] = float(phys["eta_vac"])
        if "sigma_LSF_S_m" in phys or "L_tol" in phys:
            f = float(phys.get("sigma_LSF_S_m", 11.2)) / 11.2
            cap_kw["L_um"] = Ldef * (1.0 + float(phys.get("L_tol", 0.0))) / f
        if d["Arch"] == "EXT":
            cap_kw.update(T_OTM_C=900.0, P_OTM_feed_bar=1.0, P_OTM_sweep_bar=1.0)
        cfg = "C4" if d["Arch"] == "OTM" else ("C1R" if d["Arch"] == "EXT" else d["Arch"])
        cap = PL.simulate(data, PL.Inputs(fuel=d["Fuel"], config=cfg, **RC._inp_kw(PL, cap_kw)))
        ref_kw = dict(d["ref_x"]); ref_kw.update(common); ref_kw["cell"] = cell; ref_kw["r_CO2"] = 0.0
        ref = PL.simulate(data, PL.Inputs(fuel=d["Fuel"], config="C0", **RC._inp_kw(PL, ref_kw)))
        for pre, r in (("cap__", cap), ("ref__", ref)):
            for k, v in r.items():
                if isinstance(v, (int, float, str, bool)) and k != "Traceback":
                    rec[pre + k] = v
            g = r.get("g", {})
            for k, v in (g.items() if isinstance(g, dict) else []):
                rec[f"{pre}g__{k}"] = v
    except Exception as ex:
        rec.update({"cap__Status": "ERROR", "cap__Failure": f"{type(ex).__name__}: {ex}", "Traceback": traceback.format_exc()[-600:]})
    rec["wall_s"] = time.time() - t0
    return rec


def physics(a):
    from multiprocessing import Pool
    out = Path(a.out)
    S = pd.read_csv(out / "S14_samples.csv"); des = pd.read_csv(out / "S14_designs.csv").set_index("design_id")
    ref = json.load(open(a.ref_file or (HERE / "reference_plants.json")))
    S = S[S.design_id == a.design_id].drop_duplicates("phys_key")
    nparts = int(getattr(a, "nparts", 1) or 1)
    if nparts > 1:   # disjoint deterministic slice (driver-level split only; results identical to one job)
        S = S.sort_values("phys_key").iloc[int(a.part)::nparts]
        print(f"{a.design_id}: part {a.part} of {nparts}", flush=True)
    d = des.loc[a.design_id]
    xcols = [c for c in des.columns if c.startswith("x_")]
    dd = {"design_id": a.design_id, "Fuel": d.Fuel, "Arch": d.Arch,
          "x": {c[2:]: float(d[c]) for c in xcols if pd.notna(d[c])}, "ref_x": ref[d.Fuel]["primary"]["x"]}
    cache = out / f"S14_physics_{a.design_id}.csv"
    done = set(pd.read_csv(cache, usecols=["phys_key"]).phys_key) if cache.exists() else set()
    tasks = []
    for _, r in S.iterrows():
        if r.phys_key in done:
            continue
        phys = {n: float(r[n]) for n in PHYS_ALL if n in r.index and pd.notna(r[n])}
        tasks.append((dd, phys, r.phys_key))
    print(f"{a.design_id}: {len(S)} unique physics vectors, {len(done)} cached, {len(tasks)} to run", flush=True)
    t0 = time.time(); buf = []
    with Pool(a.workers) as pool:
        for i, rec in enumerate(pool.imap_unordered(_sim_phys, tasks, chunksize=1)):
            buf.append(rec)
            if len(buf) >= 50 or i == len(tasks) - 1:
                RC.append_records(cache, buf); buf = []
                print(f"  {i + 1}/{len(tasks)}  {time.time() - t0:.0f}s", flush=True)


# ------------------------------------------------------------------ assemble
def _restore(row, pre):
    return {k[len(pre):]: v for k, v in row.items() if k.startswith(pre) and not k.startswith(pre + "g__")}


def assemble(a):
    from SALib.analyze import morris as morris_a, sobol as sobol_a
    data, PL, EC = RC.ctx()
    out = Path(a.out)
    S = pd.read_csv(out / "S14_samples.csv"); des = pd.read_csv(out / "S14_designs.csv"); t = pd.read_csv(out / "S14_parameters.csv")
    res = []
    for did in des.design_id:
        f = out / f"S14_physics_{did}.csv"
        if not f.exists():
            print("missing physics cache for", did); continue
        P = pd.read_csv(f, low_memory=False).drop_duplicates("phys_key").set_index("phys_key")
        d = des.set_index("design_id").loc[did]
        sub = S[S.design_id == did]
        for _, r in sub.iterrows():
            pr = P.loc[r.phys_key].to_dict()
            cap, ref = _restore(pr, "cap__"), _restore(pr, "ref__")
            eo = {k: float(r[k]) for k in ECON_COMMON + ["OTM_membrane_cost", "OTM_membrane_lifetime"] if k in r.index and pd.notna(r[k])}
            pk = f"price_{d.Fuel}"
            if pk in r.index and pd.notna(r[pk]):
                eo["fuel_price_USD_GJ"] = float(r[pk])
            o = {"design_id": did, "Fuel": d.Fuel, "Arch": d.Arch, "analysis": r.analysis, "row": int(r.row), "phys_key": r.phys_key,
                 "Status": cap.get("Status"), "Feasibility_failures": cap.get("Feasibility_failures", ""), "ref_Status": ref.get("Status")}
            if cap.get("Status") in ("PASS", "INFEASIBLE") and ref.get("Status") in ("PASS", "INFEASIBLE") and "P_net_kW" in cap:
                ce = EC.economics(data, cap, eo); re_ = EC.economics(data, ref, eo)
                o.update(eta=cap.get("eta_el_net"), LCOE=ce["LCOE_USD_kWh"], ref_LCOE=re_["LCOE_USD_kWh"], ref_eta=ref.get("eta_el_net"),
                         CCA=RC.cca_vs(ce, re_["LCOE_USD_kWh"], RC.intensity(re_, "gross"), "gross"),
                         CCA_fossil=RC.cca_vs(ce, re_["LCOE_USD_kWh"], RC.intensity(re_, "fossil"), "fossil"),
                         capture=cap.get("Plant_capture"), purity=cap.get("Dry_CO2_purity"), V_cell=cap.get("V_cell_V"),
                         OTM_area=cap.get("OTM_area_m2"), supp_fuel=cap.get("Supplementary_fuel_LHV_kW"),
                         aC_max=max(cap.get("aC_prereformer", np.nan), cap.get("aC_anode_inlet", np.nan)))
            for n in t.name:
                if n in r.index and pd.notna(r[n]):
                    o[f"in_{n}"] = r[n]
            res.append(o)
    R = pd.DataFrame(res); R.to_csv(out / "S14_all_outputs.csv", index=False)
    outputs = ["eta", "CCA", "LCOE"]
    # Monte Carlo statistics
    mc = []
    for did, g in R[R.analysis == "MC"].groupby("design_id"):
        row = {"design_id": did, "Fuel": g.Fuel.iloc[0], "Arch": g.Arch.iloc[0], "n": len(g), "P_PASS": float((g.Status == "PASS").mean()),
               "n_error": int((g.Status == "ERROR").sum())}
        gf = g[g.Status == "PASS"]
        row["n_feasible"] = int(len(gf)); row["n_infeasible"] = int((g.Status == "INFEASIBLE").sum())
        for o in outputs + ["CCA_fossil", "capture", "purity", "V_cell", "OTM_area", "supp_fuel"]:
            for sub, suf in ((g, ""), (gf, "_feas")):
                v = pd.to_numeric(sub[o], errors="coerce").replace([np.inf, -np.inf], np.nan).dropna() if o in sub else pd.Series(dtype=float)
                if len(v):
                    row.update({f"{o}{suf}_p05": v.quantile(0.05), f"{o}{suf}_p50": v.median(), f"{o}{suf}_p95": v.quantile(0.95), f"{o}{suf}_mean": v.mean()})
        fl = g.Feasibility_failures.fillna("").str.split("; ").explode(); fl = fl[fl.astype(bool)]
        row["failure_counts"] = json.dumps(fl.value_counts().to_dict())
        mc.append(row)
    pd.DataFrame(mc).to_csv(out / "S14_MC_summary.csv", index=False)
    # Morris
    mo = []
    for did, g in R[R.analysis == "MORRIS"].groupby("design_id"):
        d = des.set_index("design_id").loc[did]; names = design_params(t, d.Fuel, d.Arch)
        k = len(names); g = g.sort_values("row")
        U = S[(S.design_id == did) & (S.analysis == "MORRIS")].sort_values("row")
        for o in outputs:
            Y = pd.to_numeric(g[o], errors="coerce").replace([np.inf, -np.inf], np.nan).values
            Yt = Y.reshape(-1, k + 1); ok = np.all(np.isfinite(Yt), axis=1)
            Xunit = U[[f"u_{n}" for n in names]].values.reshape(-1, k + 1, k)
            if ok.sum() < 4:
                continue
            prob = {"num_vars": k, "names": names, "bounds": [[0.0, 1.0]] * k}
            Si = morris_a.analyze(prob, Xunit[ok].reshape(-1, k), Yt[ok].reshape(-1), num_levels=4, seed=1)
            for j, n in enumerate(names):
                mo.append(dict(design_id=did, Fuel=d.Fuel, Arch=d.Arch, output=o, param=n, mu_star=Si["mu_star"][j],
                               mu_star_conf=Si["mu_star_conf"][j], sigma=Si["sigma"][j], mu=Si["mu"][j], n_traj_used=int(ok.sum()),
                               n_traj_total=int(len(ok))))
    pd.DataFrame(mo).to_csv(out / "S14_Morris.csv", index=False)
    # Sobol (Saltelli, first and total order)
    so = []
    for did, g in R[R.analysis == "SOBOL"].groupby("design_id"):
        d = des.set_index("design_id").loc[did]; names = design_params(t, d.Fuel, d.Arch); k = len(names)
        g = g.sort_values("row")
        for o in outputs:
            Y = pd.to_numeric(g[o], errors="coerce").replace([np.inf, -np.inf], np.nan).values
            Yb = Y.reshape(-1, k + 2); ok = np.all(np.isfinite(Yb), axis=1)
            if ok.sum() < 16:
                continue
            prob = {"num_vars": k, "names": names, "bounds": [[0.0, 1.0]] * k}
            Si = sobol_a.analyze(prob, Yb[ok].reshape(-1), calc_second_order=False, num_resamples=500, conf_level=0.95, seed=1)
            for j, n in enumerate(names):
                so.append(dict(design_id=did, Fuel=d.Fuel, Arch=d.Arch, output=o, param=n, S1=Si["S1"][j], S1_conf=Si["S1_conf"][j],
                               ST=Si["ST"][j], ST_conf=Si["ST_conf"][j], N_used=int(ok.sum()), N_total=int(len(ok))))
    pd.DataFrame(so).to_csv(out / "S14_Sobol.csv", index=False)
    # ranking robustness on the common Monte Carlo sample (paired by row)
    mcR = R[R.analysis == "MC"].copy()
    rk = []
    for subset in ("all_samples", "all_designs_feasible"):
        for arch, g in mcR.groupby("Arch"):
            piv_c = g.pivot_table(index="row", columns="Fuel", values="CCA", aggfunc="first")
            piv_e = g.pivot_table(index="row", columns="Fuel", values="eta", aggfunc="first")
            if subset == "all_designs_feasible":
                st = g.assign(ok=(g.Status == "PASS")).pivot_table(index="row", columns="Fuel", values="ok", aggfunc="first")
                keep = st.index[st.all(axis=1)]
                piv_c, piv_e = piv_c.loc[piv_c.index.intersection(keep)], piv_e.loc[piv_e.index.intersection(keep)]
            for metric, piv, asc in (("CCA", piv_c, True), ("eta", piv_e, False)):
                piv = piv.replace([np.inf, -np.inf], np.nan).dropna()
                if piv.shape[1] < 2 or not len(piv):
                    continue
                best = piv.idxmin(axis=1) if asc else piv.idxmax(axis=1)
                order = piv.apply(lambda s_: " > ".join(s_.sort_values(ascending=asc).index), axis=1)
                for fuel in piv.columns:
                    rk.append(dict(subset=subset, Arch=arch, metric=metric, item=fuel, probability=float((best == fuel).mean()), n=int(len(piv)),
                                   kind="P(rank 1)"))
                for od, pr in order.value_counts(normalize=True).items():
                    rk.append(dict(subset=subset, Arch=arch, metric=metric, item=od, probability=float(pr), n=int(len(piv)),
                                   kind="P(order), best first"))
        for fuel, g in mcR.groupby("Fuel"):
            if subset == "all_designs_feasible":
                st = g.assign(ok=(g.Status == "PASS")).pivot_table(index="row", columns="Arch", values="ok", aggfunc="first")
                keep = st.index[st.all(axis=1)]; g = g[g.row.isin(keep)]
            pc = g.pivot_table(index="row", columns="Arch", values="CCA", aggfunc="first").replace([np.inf, -np.inf], np.nan).dropna()
            pe = g.pivot_table(index="row", columns="Arch", values="eta", aggfunc="first").dropna()
            if {"OTM", "EXT"} <= set(pc.columns):
                rk.append(dict(subset=subset, Arch="OTM_vs_EXT", metric="CCA", item=fuel, probability=float((pc.OTM < pc.EXT).mean()), n=int(len(pc)),
                               kind="P(OTM lower CCA)"))
            if {"OTM", "EXT"} <= set(pe.columns):
                rk.append(dict(subset=subset, Arch="OTM_vs_EXT", metric="eta", item=fuel, probability=float((pe.OTM > pe.EXT).mean()), n=int(len(pe)),
                               kind="P(OTM higher eta)"))
    pd.DataFrame(rk).to_csv(out / "S14_ranking_robustness.csv", index=False)
    print(pd.DataFrame(mc).drop(columns=["failure_counts"], errors="ignore").round(4).to_string())


def run(a):
    out = Path(a.out)
    if not (out / "S14_samples.csv").exists():
        prepare(a)
    physics(a)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["prepare", "physics", "assemble", "run"])
    ap.add_argument("--out", required=True); ap.add_argument("--designs"); ap.add_argument("--design-id", dest="design_id")
    ap.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 2)); ap.add_argument("--ref-file", dest="ref_file")
    ap.add_argument("--n-mc", dest="n_mc", type=int, default=512); ap.add_argument("--morris-r", dest="morris_r", type=int, default=20)
    ap.add_argument("--sobol-n", dest="sobol_n", type=int, default=256); ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--part", type=int, default=0); ap.add_argument("--nparts", type=int, default=1)
    a = ap.parse_args()
    {"prepare": prepare, "physics": physics, "assemble": assemble, "run": run}[a.mode](a)
