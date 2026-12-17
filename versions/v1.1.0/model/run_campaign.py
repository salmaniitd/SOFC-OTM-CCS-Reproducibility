"""Campaign driver for SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0 (local or Kaggle). Restartable; every evaluation is kept.

Driver revision A (2026-12-15, GATE3_AMENDMENT_A_CCA_REFERENCE.md). The plant and economics modules are unchanged.
  The V1.0.8 'matched C0' sets r_AOGR = 0 in the reference while the capture plant may recycle anode off-gas, so an optimiser
  lowers the CO2 avoidance cost (CCA) by degrading the reference (pilot evidence: min-CCA points at U_f = 0.70, S/C = 4.0,
  r_AOGR = 0.60 with a 9-point efficiency gap to the reference). Reference options (--cca-ref):
    fixed   (default) CCA against a fixed, independently optimised no-capture plant per fuel: C0 at minimum LCOE over the same
            SOFC design space including AOGR (reference_plants.json, produced by mode 'ref').
    matched C0 at the same SOFC operating point including the same AOGR (capture-specific items removed).
    legacy  V1.0.8 definition (matched C0 with r_AOGR = 0); kept only to reproduce the legacy pilots.
  The matched-with-AOGR CCA is recorded for every capture evaluation as an audit value (CCA_matched_USD_t).

Modes
  screen  : 900-case design screen (V8 sheet 11_Simulation_Design, original Case_IDs, configuration C2)
  nsga    : NSGA-II (pymoo) for one fuel, architecture OTM (C4) or EXT (C1R), one seed; objectives (-eta_net, CCA);
            per-generation history, hypervolume, feasibility and constraint statistics
  ref     : NSGA-II for the no-capture plant C0 (objectives -eta_net, LCOE) over the SOFC design space incl. AOGR, then a
            bounded Powell polish of the minimum-LCOE design; writes reference_plant_<fuel>.json
  points  : evaluate given design points (CSV) for OTM/EXT (used by UQ/sensitivity post-processing)
Examples
  python run_campaign.py screen --out OUT --workers 4
  python run_campaign.py ref  --fuel Methane --seed 11 --pop 48 --gen 100 --workers 4 --out OUT
  python run_campaign.py nsga --fuel Methane --arch OTM --seed 11 --pop 48 --gen 100 --workers 4 --out OUT
"""
from __future__ import annotations
import argparse, json, math, os, pickle, platform, sys, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(k, "1")

import numpy as np
import pandas as pd

VERSION = "SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0"
DRIVER_REV = "A-2026-12-15"
REF_FILE_DEFAULT = HERE / "reference_plants.json"
# decision variables (name, low, high) - V1.1.0 bounds (Gate 2 application domain)
VARS_OTM = [("T_SOFC_C", 700, 850), ("P_sys_bar", 1.0, 2.0), ("j_A_cm2", 0.2, 0.8), ("U_f", 0.70, 0.90),
            ("S_C", 0.5, 4.0), ("T_pre_C", 450, 750), ("T_OTM_C", 800, 950), ("P_OTM_feed_bar", 1.0, 2.5),
            ("P_OTM_sweep_bar", 0.15, 1.0), ("lambda_excess", 0.0, 0.15), ("r_AOGR", 0.0, 0.6), ("r_CO2", 0.0, 0.5)]
VARS_EXT = [v for v in VARS_OTM if v[0] not in ("T_OTM_C", "P_OTM_feed_bar", "P_OTM_sweep_bar")]
VARS_REF = [v for v in VARS_EXT if v[0] not in ("lambda_excess", "r_CO2")]      # no-capture plant C0
CONSTRAINTS = ["cell_voltage_low", "cell_voltage_high", "positive_net_power", "element_balance", "carbon_activity_pre",
               "carbon_activity_anode", "c2plus_to_anode", "cathode_O2_util", "stack_thermal", "residual_combustibles",
               "co2_capture", "dry_co2_purity", "omr_convergence", "energy_balance", "reference_C0_feasible"]
_CTX = {}
_REF = {}


def ctx():
    """Per-process model context (workbook + modules)."""
    if "data" not in _CTX:
        import importlib.util
        v108 = HERE / "v108" / "SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8.py"
        sys.path.insert(0, str(HERE / "omr_pinned"))
        spec = importlib.util.spec_from_file_location("v108", v108)
        mod = importlib.util.module_from_spec(spec); sys.modules["v108"] = mod; spec.loader.exec_module(mod)
        import pandas as _pd, logging
        mod.pd = _pd; mod.np = np
        lg = logging.getLogger("campaign"); lg.setLevel(logging.WARNING)
        _CTX["data"] = mod.load_workbook_contract(HERE / "v108" / "SOFC_External_Data_Robust_V8_0D_READY.xlsx", lg)
        from sofc_v110 import plant, econ
        _CTX["plant"], _CTX["econ"] = plant, econ
    return _CTX["data"], _CTX["plant"], _CTX["econ"]


def append_records(path, recs):
    """Append records to a CSV with columns aligned by name (revA fix: DataFrame.to_csv(mode='a') wrote batches whose
    first record had a different key order under the existing header, i.e. misaligned columns)."""
    path = Path(path)
    df = pd.DataFrame(recs)
    if not path.exists():
        df.to_csv(path, index=False)
        return
    header = pd.read_csv(path, nrows=0).columns.tolist()
    if any(c not in header for c in df.columns):
        old = pd.read_csv(path, low_memory=False)
        pd.concat([old, df], ignore_index=True).to_csv(path, index=False)
    else:
        df.reindex(columns=header).to_csv(path, mode="a", header=False, index=False)


def _inp_kw(PL, kw):
    return {k: v for k, v in kw.items() if k in PL.Inputs.__dataclass_fields__}


def intensity(e, basis="gross"):
    k = "Annual_emissions_tCO2_y" if basis == "gross" else "Annual_fossil_emissions_tCO2_y"
    E = e.get("Annual_energy_kWh_y", 0.0)
    return e[k] / E if E > 1e-20 and k in e else float("nan")


def cca_vs(ce, lcoe_ref, i_ref, basis="gross"):
    """Electricity-normalised CO2 avoidance cost (USD/t) against a fixed reference (LCOE USD/kWh, intensity t/kWh)."""
    if ce.get("Annual_energy_kWh_y", 0) <= 1e-20 or not np.isfinite(ce.get("LCOE_USD_kWh", np.inf)):
        return float("inf")
    ic = intensity(ce, basis)
    if not np.isfinite(i_ref) or i_ref - ic <= 1e-15:
        return float("inf")
    return (ce["LCOE_USD_kWh"] - lcoe_ref) / (i_ref - ic)


def fixed_reference(fuel, ref_file=None, econ_over=None, which="primary"):
    """Fixed reference plant of a fuel; with economic overrides its LCOE/intensity are recomputed at the fixed design."""
    path = str(ref_file or REF_FILE_DEFAULT)
    if path not in _REF:
        _REF[path] = json.load(open(path))
    R = _REF[path][fuel][which]
    if not econ_over:
        return R
    key = (path, fuel, which, json.dumps(econ_over, sort_keys=True))
    if key not in _REF:
        data, PL, EC = ctx()
        r = PL.simulate(data, PL.Inputs(fuel=fuel, config="C0", **_inp_kw(PL, {**R.get("extra", {}), **R["x"], "r_CO2": 0.0})))
        e = EC.economics(data, r, econ_over)
        _REF[key] = dict(R, LCOE_USD_kWh=e["LCOE_USD_kWh"], I_gross_t_kWh=intensity(e, "gross"),
                         I_fossil_t_kWh=intensity(e, "fossil"), econ_over=econ_over)
    return _REF[key]


def evaluate_design(fuel, arch, x_dict, extra=None, cca_ref="fixed", ref_file=None):
    """Return objectives, constraint vector and record for one capture design (OTM -> C4, EXT -> C1R)."""
    data, PL, EC = ctx()
    cfg = "C4" if arch == "OTM" else "C1R"
    kw = dict(extra or {}); kw.update(x_dict)
    if arch == "EXT":
        kw.update(T_OTM_C=900.0, P_OTM_feed_bar=1.0, P_OTM_sweep_bar=1.0)
    eo = kw.get("econ_over")
    cap = PL.simulate(data, PL.Inputs(fuel=fuel, config=cfg, **_inp_kw(PL, kw)))
    # matched C0 at the same SOFC operating point; capture-specific CO2 recycle removed; AOGR kept unless legacy
    ref_kw = _inp_kw(PL, kw); ref_kw.update(r_CO2=0.0)
    if cca_ref == "legacy":
        ref_kw.update(r_AOGR=0.0)
    ref = PL.simulate(data, PL.Inputs(fuel=fuel, config="C0", **ref_kw))
    ce = EC.economics(data, cap, eo); re_ = EC.economics(data, ref, eo)
    cca_m = EC.avoidance_cost(ce, re_); cca_mf = EC.avoidance_cost(ce, re_, "fossil")
    g = dict(cap.get("g", {}))
    g["energy_balance"] = cap.get("Energy_balance_error_pct", 1e6) - 1.0
    ref_id = "matched_C0" if cca_ref == "matched" else ("legacy_matched_C0_rAOGR0" if cca_ref == "legacy" else "")
    if cca_ref == "fixed":
        R = fixed_reference(fuel, ref_file, eo)
        cca = cca_vs(ce, R["LCOE_USD_kWh"], R["I_gross_t_kWh"], "gross")
        cca_f = cca_vs(ce, R["LCOE_USD_kWh"], R["I_fossil_t_kWh"], "fossil")
        g["reference_C0_feasible"] = -1.0          # fixed reference plant, feasible by construction
        ref_id = R["id"]
    else:
        cca, cca_f = cca_m, cca_mf
        g["reference_C0_feasible"] = -1.0 if ref.get("Status") == "PASS" else 1.0
    gv = np.array([g.get(c, 1e6) if np.isfinite(g.get(c, 1e6)) else 1e6 for c in CONSTRAINTS], float)
    ok = cap.get("Status") in ("PASS", "INFEASIBLE") and np.isfinite(cca) and np.isfinite(cap.get("eta_el_net", np.nan))
    F = np.array([-cap["eta_el_net"], cca]) if ok else np.array([10.0, 1e6])
    if not ok:
        gv = np.maximum(gv, 10.0)
    rec = {**{f"x_{k}": v for k, v in x_dict.items()}, "Fuel": fuel, "Arch": arch, "Status": cap.get("Status"),
           "Failure": cap.get("Failure", ""), "Feasibility_failures": cap.get("Feasibility_failures", ""),
           "Driver_rev": DRIVER_REV, "CCA_ref_mode": cca_ref, "CCA_ref_id": ref_id,
           "C0_Status": ref.get("Status"), "CCA_USD_t": cca, "CCA_fossil_USD_t": cca_f,
           "CCA_matched_USD_t": cca_m, "CCA_matched_fossil_USD_t": cca_mf,
           "I_gross_t_kWh": intensity(ce, "gross"), "I_fossil_t_kWh": intensity(ce, "fossil"),
           "Feasible": bool(ok and np.all(gv <= 0)), "Max_CV": float(np.max(gv))}
    for k, v in cap.items():
        if isinstance(v, (int, float, str, bool)) and k not in ("Traceback",):
            rec[k] = v
    for k, v in ce.items():
        rec[f"econ_{k}"] = v
    for k in ("eta_el_net", "P_net_kW", "Supplementary_fuel_LHV_kW", "Specific_CO2_kg_kWh", "V_cell_V", "r_AOGR"):
        rec[f"C0_{k}"] = ref.get(k)
    rec["C0_LCOE_USD_kWh"] = re_.get("LCOE_USD_kWh")
    return F, gv, rec


def evaluate_c0(fuel, x_dict, extra=None):
    """No-capture plant C0 for the reference optimisation: objectives (-eta_net, LCOE)."""
    data, PL, EC = ctx()
    kw = dict(extra or {}); kw.update(x_dict); kw.update(r_CO2=0.0)
    r = PL.simulate(data, PL.Inputs(fuel=fuel, config="C0", **_inp_kw(PL, kw)))
    e = EC.economics(data, r, kw.get("econ_over"))
    g = dict(r.get("g", {}))
    g["energy_balance"] = r.get("Energy_balance_error_pct", 1e6) - 1.0
    g["reference_C0_feasible"] = -1.0
    gv = np.array([g.get(c, 1e6) if np.isfinite(g.get(c, 1e6)) else 1e6 for c in CONSTRAINTS], float)
    lcoe = e.get("LCOE_USD_kWh", np.inf)
    ok = r.get("Status") in ("PASS", "INFEASIBLE") and np.isfinite(lcoe) and np.isfinite(r.get("eta_el_net", np.nan))
    F = np.array([-r["eta_el_net"], lcoe]) if ok else np.array([10.0, 1e3])
    if not ok:
        gv = np.maximum(gv, 10.0)
    rec = {**{f"x_{k}": v for k, v in x_dict.items()}, "Fuel": fuel, "Arch": "C0", "Status": r.get("Status"),
           "Failure": r.get("Failure", ""), "Feasibility_failures": r.get("Feasibility_failures", ""), "Driver_rev": DRIVER_REV,
           "I_gross_t_kWh": intensity(e, "gross") if ok else np.nan, "I_fossil_t_kWh": intensity(e, "fossil") if ok else np.nan,
           "Feasible": bool(ok and np.all(gv <= 0)), "Max_CV": float(np.max(gv))}
    for k, v in r.items():
        if isinstance(v, (int, float, str, bool)) and k not in ("Traceback",):
            rec[k] = v
    for k, v in e.items():
        rec[f"econ_{k}"] = v
    return F, gv, rec


# ---------------------------------------------------------------- screen
def _screen_one(row):
    data, PL, EC = ctx()
    t0 = time.time()
    try:
        fuel = str(row["Fuel"])
        inp = PL.Inputs(fuel=fuel, config="C2", Q_LHV_kW=float(row["Thermal_Input_kW_LHV"]), T_SOFC_C=float(row["Temperature_C"]),
                        P_sys_bar=float(row["Pressure_bar"]), S_C=float(row["S_C"]), U_f=float(row["Fuel_Utilization"]),
                        j_A_cm2=float(row["Current_Density_A_cm2"]), lambda_excess=float(row["Oxy_Combustor_Excess_O2"]),
                        T_cond_C=float(row["Condenser_T_C"]), P_CO2_final_bar=float(row["CO2_Final_Pressure_bar"]),
                        biogas_ch4_fraction=float(row["Biogas_CH4_Fraction"]) if fuel == "Biogas" else 0.6,
                        T_pre_C=650.0, T_OTM_C=900.0, P_OTM_feed_bar=1.5, P_OTM_sweep_bar=0.5)
        r = PL.simulate(data, inp)
        e = EC.economics(data, r)
        out = {"Case_ID": row["Case_ID"], "Run_Group": row.get("Run_Group"), **{k: v for k, v in r.items() if isinstance(v, (int, float, str, bool)) and k != "Traceback"},
               **{f"econ_{k}": v for k, v in e.items()}}
        out["Traceback"] = r.get("Traceback", "")
    except Exception as ex:
        out = {"Case_ID": row["Case_ID"], "Status": "ERROR", "Failure": f"{type(ex).__name__}: {ex}", "Traceback": traceback.format_exc()[-800:]}
    out["Wall_s"] = time.time() - t0
    return out


def run_screen(args):
    data, PL, EC = ctx()
    design = data.sheets["11_Simulation_Design"].dropna(subset=["Case_ID"]).copy()
    if args.limit:
        design = design.iloc[: args.limit]
    outdir = Path(args.out); outdir.mkdir(parents=True, exist_ok=True)
    ck = outdir / "screen_results.csv"
    done = set(pd.read_csv(ck).Case_ID.astype(str)) if ck.exists() else set()
    todo = [r for _, r in design.iterrows() if str(r["Case_ID"]) not in done]
    print(f"screen: {len(design)} cases, {len(done)} done, {len(todo)} to run", flush=True)
    from multiprocessing import Pool
    with Pool(args.workers) as pool:
        batch = []
        for i, res in enumerate(pool.imap_unordered(_screen_one, [r.to_dict() for r in todo], chunksize=1)):
            batch.append(res)
            if len(batch) >= 20 or i == len(todo) - 1:
                append_records(ck, batch); batch = []
                print(f"  {i + 1}/{len(todo)}", flush=True)


# ---------------------------------------------------------------- nsga / ref
def _hv(F_feas, kind="cca"):
    from pymoo.indicators.hv import HV
    if len(F_feas) == 0:
        return 0.0
    f1 = (F_feas[:, 0] + 0.75) / 0.6          # -eta in [-0.75, -0.15]
    if kind == "cca":
        f2 = (np.clip(F_feas[:, 1], -300, 1500) + 300) / 1800.0
    else:                                      # LCOE in [0, 0.6] USD/kWh
        f2 = np.clip(F_feas[:, 1], 0.0, 0.6) / 0.6
    return float(HV(ref_point=np.array([1.1, 1.1]))(np.column_stack([f1, f2])))


def _eval_x(task):
    fuel, arch, names, x, opts = task
    xd = dict(zip(names, map(float, x)))
    try:
        if arch == "C0":
            F, G, rec = evaluate_c0(fuel, xd, opts.get("extra"))
        else:
            F, G, rec = evaluate_design(fuel, arch, xd, opts.get("extra"), opts.get("cca_ref", "fixed"), opts.get("ref_file"))
    except Exception as ex:
        F, G, rec = np.array([10.0, 1e6]), np.full(len(CONSTRAINTS), 10.0), {"Status": "ERROR", "Failure": f"{type(ex).__name__}: {ex}",
                                                                              "Traceback": traceback.format_exc()[-800:],
                                                                              **{f"x_{k}": v for k, v in xd.items()}}
    return F, G, rec


def _opts(args):
    return dict(extra=json.loads(args.extra) if args.extra else None, cca_ref=args.cca_ref,
                ref_file=args.ref_file or str(REF_FILE_DEFAULT))


def run_nsga(args):
    from pymoo.core.problem import Problem
    from pymoo.algorithms.moo.nsga2 import NSGA2
    from pymoo.termination import get_termination
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
    from multiprocessing import Pool
    is_ref = args.mode == "ref"
    arch = "C0" if is_ref else args.arch
    VARS = VARS_REF if is_ref else (VARS_OTM if args.arch == "OTM" else VARS_EXT)
    names = [v[0] for v in VARS]; xl = np.array([v[1] for v in VARS], float); xu = np.array([v[2] for v in VARS], float)
    opts = _opts(args)
    tag = f"_{args.tag}" if args.tag else ""
    outdir = Path(args.out) / (f"ref_{args.fuel}_C0_seed{args.seed}{tag}" if is_ref else f"nsga_{args.fuel}_{args.arch}_seed{args.seed}{tag}")
    outdir.mkdir(parents=True, exist_ok=True)
    pool = Pool(args.workers)
    all_rec_path = outdir / "all_evaluations.csv"
    hist_path = outdir / "generation_history.csv"

    class P(Problem):
        def __init__(self):
            super().__init__(n_var=len(names), n_obj=2, n_ieq_constr=len(CONSTRAINTS), xl=xl, xu=xu)

        def _evaluate(self, X, out, *a, **k):
            res = pool.map(_eval_x, [(args.fuel, arch, names, x, opts) for x in X])
            out["F"] = np.array([r[0] for r in res]); out["G"] = np.array([r[1] for r in res])
            recs = [r[2] for r in res]
            for rr in recs:
                rr["generation"] = self._gen
            append_records(all_rec_path, recs)

    prob = P(); prob._gen = 0
    ck = outdir / "checkpoint.pkl"
    if ck.exists():
        algo = pickle.load(open(ck, "rb")); print("resumed from generation", algo.n_gen, flush=True)
    else:
        algo = NSGA2(pop_size=args.pop, eliminate_duplicates=True)
        algo.setup(prob, termination=get_termination("n_gen", args.gen), seed=args.seed, verbose=False)
    algo.problem = prob
    t0 = time.time()
    gen_counter = int(pd.read_csv(hist_path).generation.max()) if hist_path.exists() else 0
    while algo.has_next():
        gen_counter += 1
        prob._gen = gen_counter
        algo.next()
        pop = algo.pop
        F = pop.get("F"); G = pop.get("G"); CV = pop.get("CV").reshape(-1)
        feas = CV <= 0
        Ff = F[feas]
        nd = Ff[NonDominatedSorting().do(Ff, only_non_dominated_front=True)] if len(Ff) else Ff
        row = dict(generation=gen_counter, pymoo_n_gen=algo.n_gen, n_evals=algo.evaluator.n_eval, feasible_fraction=float(feas.mean()),
                   n_feasible=int(feas.sum()), n_nondominated=int(len(nd)), HV=_hv(nd, "lcoe" if is_ref else "cca"),
                   cv_min=float(CV.min()), cv_median=float(np.median(CV)), best_eta=float(-Ff[:, 0].max()) if len(Ff) else np.nan,
                   best_obj2=float(Ff[:, 1].min()) if len(Ff) else np.nan, wall_s=time.time() - t0)
        row["best_LCOE" if is_ref else "best_CCA"] = row["best_obj2"]
        for j, c in enumerate(CONSTRAINTS):
            row[f"viol_frac_{c}"] = float((G[:, j] > 0).mean())
        append_records(hist_path, [row])
        algo.problem = None
        pickle.dump(algo, open(ck, "wb"))
        algo.problem = prob
        print(f"gen {gen_counter}: evals {algo.evaluator.n_eval} feas {row['feasible_fraction']:.2f} HV {row['HV']:.4f} "
              f"eta {row['best_eta']:.4f} {'LCOE' if is_ref else 'CCA'} {row['best_obj2']:.4f} t {row['wall_s']:.0f}s", flush=True)
    pop = algo.pop
    np.save(outdir / "final_X.npy", pop.get("X")); np.save(outdir / "final_F.npy", pop.get("F")); np.save(outdir / "final_G.npy", pop.get("G"))
    pool.close()
    json.dump(dict(version=VERSION, driver_rev=DRIVER_REV, mode=args.mode, fuel=args.fuel, arch=arch, seed=args.seed, pop=args.pop,
                   gen=args.gen, n_evals=int(algo.evaluator.n_eval), wall_s=time.time() - t0, vars=VARS, constraints=CONSTRAINTS,
                   cca_ref=None if is_ref else opts["cca_ref"], ref_file=None if is_ref else opts["ref_file"], extra=opts["extra"],
                   python=platform.python_version(), cpu_count=os.cpu_count()), open(outdir / "run_info.json", "w"), indent=2)
    if is_ref:
        select_reference(args, outdir, names, xl, xu, opts)


def _pick(df, how):
    f = df[df.Feasible == True]
    if how == "min_LCOE":
        return f.loc[f.econ_LCOE_USD_kWh.idxmin()]
    if how == "max_eta":
        return f.loc[f.eta_el_net.idxmax()]
    # knee: non-dominated point farthest from the line joining the two extremes (normalised objectives)
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
    F = np.column_stack([-f.eta_el_net.values, f.econ_LCOE_USD_kWh.values])
    nd = f.iloc[NonDominatedSorting().do(F, only_non_dominated_front=True)]
    Fn = np.column_stack([-nd.eta_el_net.values, nd.econ_LCOE_USD_kWh.values])
    lo, hi = Fn.min(0), Fn.max(0)
    Z = (Fn - lo) / np.where(hi - lo > 0, hi - lo, 1.0)
    a, b = Z[np.argmin(Z[:, 0])], Z[np.argmin(Z[:, 1])]
    u, w = b - a, Z - a
    d = np.abs(u[0] * w[:, 1] - u[1] * w[:, 0]) / max(np.linalg.norm(u), 1e-12)
    return nd.iloc[int(np.argmax(d))]


def _ref_entry(rec, names, fuel, how, extra):
    return dict(id=f"C0_{fuel}_{how}_{DRIVER_REV}", rule=how, x={n: float(rec[f"x_{n}"]) for n in names}, extra=extra or {},
                LCOE_USD_kWh=float(rec["econ_LCOE_USD_kWh"]), I_gross_t_kWh=float(rec["I_gross_t_kWh"]),
                I_fossil_t_kWh=float(rec["I_fossil_t_kWh"]), eta_el_net=float(rec["eta_el_net"]), P_net_kW=float(rec["P_net_kW"]),
                V_cell_V=float(rec["V_cell_V"]), Supplementary_fuel_LHV_kW=float(rec.get("Supplementary_fuel_LHV_kW", np.nan)),
                Specific_CO2_kg_kWh=float(rec.get("Specific_CO2_kg_kWh", np.nan)), Status=str(rec["Status"]))


def select_reference(args, outdir, names, xl, xu, opts):
    """Pick reference designs from the archive and polish the minimum-LCOE design (bounded Powell, feasible-only accept)."""
    from scipy.optimize import minimize
    df = pd.read_csv(outdir / "all_evaluations.csv", low_memory=False)
    best = _pick(df, "min_LCOE")
    x0 = np.array([(float(best[f"x_{n}"]) - lo) / (hi - lo) for n, lo, hi in zip(names, xl, xu)])
    log = []

    def fobj(z):
        z = np.clip(z, 0, 1)
        xd = {n: float(lo + zz * (hi - lo)) for n, zz, lo, hi in zip(names, z, xl, xu)}
        F, G, rec = _eval_x((args.fuel, "C0", names, list(xd.values()), opts))
        rec["polish_eval"] = len(log) + 1
        log.append(rec)
        return float(F[1]) + 10.0 * float(np.sum(np.maximum(G, 0.0)))

    t0 = time.time()
    res = minimize(fobj, x0, method="Powell", bounds=[(0.0, 1.0)] * len(names),
                   options=dict(xtol=1e-3, ftol=1e-7, maxfev=int(args.polish_maxfev)))
    pol = pd.DataFrame(log); pol.to_csv(outdir / "polish_evaluations.csv", index=False)
    feas = pol[pol.Feasible == True]
    polished = feas.loc[feas.econ_LCOE_USD_kWh.idxmin()] if len(feas) else None
    use = polished if (polished is not None and polished.econ_LCOE_USD_kWh < best.econ_LCOE_USD_kWh) else best
    out = {"primary": _ref_entry(use, names, args.fuel, "min_LCOE", opts["extra"]),
           "nsga_min_LCOE": _ref_entry(best, names, args.fuel, "min_LCOE_nsga", opts["extra"]),
           "max_eta": _ref_entry(_pick(df, "max_eta"), names, args.fuel, "max_eta", opts["extra"]),
           "knee": _ref_entry(_pick(df, "knee"), names, args.fuel, "knee", opts["extra"]),
           "polish": dict(method="Powell (bounded, normalised x, penalty 10*sum(max(g,0)); feasible-only accept)",
                          n_evals=len(log), wall_s=time.time() - t0, scipy_message=str(res.message),
                          LCOE_nsga=float(best.econ_LCOE_USD_kWh), LCOE_polished=float(use.econ_LCOE_USD_kWh)),
           "source_run": outdir.name, "driver_rev": DRIVER_REV}
    json.dump({args.fuel: out}, open(outdir / f"reference_plant_{args.fuel}.json", "w"), indent=2)
    print(f"reference {args.fuel}: LCOE nsga {best.econ_LCOE_USD_kWh:.5f} -> polished {use.econ_LCOE_USD_kWh:.5f} USD/kWh "
          f"({len(log)} polish evals)", flush=True)


def run_points(args):
    pts = pd.read_csv(args.points)
    from multiprocessing import Pool
    outdir = Path(args.out); outdir.mkdir(parents=True, exist_ok=True)
    opts = _opts(args)
    tasks = []
    for _, r in pts.iterrows():
        VARS = VARS_OTM if r["Arch"] == "OTM" else (VARS_REF if r["Arch"] == "C0" else VARS_EXT)
        x = [float(r[f"x_{n}"]) for n, _, _ in VARS]
        o = dict(opts)
        if "extra_json" in r and isinstance(r["extra_json"], str) and r["extra_json"]:
            o["extra"] = {**(opts["extra"] or {}), **json.loads(r["extra_json"])}
        tasks.append((r["Fuel"], r["Arch"], [n for n, _, _ in VARS], x, o))
    with Pool(args.workers) as pool:
        res = pool.map(_eval_x, tasks)
    out = pd.DataFrame([r[2] for r in res])
    if "point_id" in pts.columns:
        out.insert(0, "point_id", pts["point_id"].values)
    out.to_csv(outdir / (args.points_out or "points_results.csv"), index=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["screen", "nsga", "ref", "points"])
    ap.add_argument("--out", required=True); ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    ap.add_argument("--fuel"); ap.add_argument("--arch", default="OTM"); ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--pop", type=int, default=48); ap.add_argument("--gen", type=int, default=60)
    ap.add_argument("--limit", type=int, default=0); ap.add_argument("--points"); ap.add_argument("--points-out", dest="points_out")
    ap.add_argument("--cca-ref", dest="cca_ref", choices=["fixed", "matched", "legacy"], default="fixed")
    ap.add_argument("--ref-file", dest="ref_file"); ap.add_argument("--extra", help="JSON dict of Inputs overrides / econ_over")
    ap.add_argument("--tag", default=""); ap.add_argument("--polish-maxfev", dest="polish_maxfev", type=int, default=400)
    a = ap.parse_args()
    {"screen": run_screen, "nsga": run_nsga, "ref": run_nsga, "points": run_points}[a.mode](a)
