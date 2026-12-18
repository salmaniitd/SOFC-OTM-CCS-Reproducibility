#!/usr/bin/env python3
"""Re-derive the best-known Pareto fronts and knees from the 60 raw NSGA-II archives (release asset) and compare them
with the published results in results/optimization/final_fronts/.

    python scripts/rederive_fronts.py <ASSETS_DIR> [OUTPUT_DIR]

ASSETS_DIR = extracted SOFC_V110_optimisation_archives.zip (any layout; files are located by run name and SHA-256).
Steps (identical rules to the archived post-processing):
  1. load 60 archives (30 production a_C <= 0.95 runs, 30 conservative a_C <= 0.50 runs; 48 x 120 = 5,760 evaluations each)
  2. re-derive feasibility from the archived columns with the frozen driver logic; must reproduce every archived Feasible flag
  3. remove invalid rows and duplicate decision vectors (production runs first)
  4. re-cost every eligible evaluation under the final I1 convention (no OTM-specific installation multiplier) and the original
     convention (must reproduce the archived LCOE exactly)
  5. fronts (max eta, min CCA vs the fixed production C0 references; the constraint-consistent a_C <= 0.50 reference separately)
     and knees (maximum distance to the extreme-point line of the min-max normalised front)
  6. supplementary re-selections by carbon-activity limit (0.95/0.90/0.80/0.70/0.50) and per-pass U_f limit (0.90/0.85/0.80)
Runtime about 3-6 min on a laptop CPU (economics of about 312,000 evaluations)."""
import hashlib, json, math, sys, time
from pathlib import Path
import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parents[1]; MODEL = ROOT / "model"; FF = ROOT / "results/optimization/final_fronts"
ASSETS = Path(sys.argv[1]); OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "verification_output/rederived_fronts"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(MODEL))
import run_campaign as RC   # noqa: E402
FUELS, ARCHS = ("Biogas", "Methane", "Propane"), ("EXT", "OTM")
XC = ["x_T_SOFC_C", "x_P_sys_bar", "x_j_A_cm2", "x_U_f", "x_S_C", "x_T_pre_C", "x_lambda_excess", "x_r_AOGR", "x_r_CO2",
      "x_T_OTM_C", "x_P_OTM_feed_bar", "x_P_OTM_sweep_bar"]
CARBON = {"carbon_activity_pre", "carbon_activity_anode"}
LOG, FAIL = {}, []


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def front(e, c):
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
    F = np.column_stack([-e, c]); ok = np.isfinite(F).all(1); idx = np.where(ok)[0]
    nd = idx[NonDominatedSorting().do(F[ok], only_non_dominated_front=True)]
    return nd[np.argsort(-e[nd])]


def knee(e, c):
    Z = np.column_stack([-e, c]); lo, hi = Z.min(0), Z.max(0); Z = (Z - lo) / np.where(hi - lo > 0, hi - lo, 1)
    a, b = Z[np.argmin(Z[:, 0])], Z[np.argmin(Z[:, 1])]; u, w = b - a, Z - a
    return int(np.argmax(np.abs(u[0] * w[:, 1] - u[1] * w[:, 0])))


def check(name, ok, detail):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)
    if not ok:
        FAIL.append(name)


data, PL, EC = RC.ctx()
REF = json.loads((MODEL / "reference_plants.json").read_text()); REF50 = json.loads((MODEL / "reference_plants_aC050.json").read_text())
inv = pd.read_csv(FF / "S29_archive_inventory.csv")
files = {}
for f in ASSETS.rglob("all_evaluations.csv"):
    files[f.parent.name] = f
frames = []
for r in inv.itertuples():
    f = files.get(r.run)
    if f is None or sha(f) != r.sha256:
        check(f"archive {r.run}", False, "missing or SHA-256 differs from the inventory"); continue
    d = pd.read_csv(f, low_memory=False)
    d["campaign"] = r.campaign; d["run"] = r.run; d["seed"] = int(r.seed); d["row_in_run"] = np.arange(len(d))
    frames.append(d)
if FAIL:
    sys.exit(1)
A = pd.concat(frames, ignore_index=True)
check("archives", len(frames) == 60 and len(A) == 345600, f"{len(frames)} runs, {len(A)} evaluations, all SHA-256 verified")

# ---- feasibility re-derivation
batch = A.row_in_run.values // 48 + 1
eta = pd.to_numeric(A.eta_el_net, errors="coerce"); gen = pd.to_numeric(A.generation, errors="coerce")
A["row_valid"] = ((gen == batch) | A.Driver_rev.astype(str).str.startswith("A")) & ((eta <= 1) | eta.isna())
A["ident_ok"] = (eta - pd.to_numeric(A.P_net_kW, errors="coerce") / pd.to_numeric(A.Total_primary_fuel_kW, errors="coerce")).abs() <= 1e-9
A["eval_ok"] = A.Status.isin(["PASS", "INFEASIBLE"]) & np.isfinite(eta) & np.isfinite(pd.to_numeric(A.CCA_USD_t, errors="coerce"))
fails = A.Feasibility_failures.fillna("").astype(str).str.split("; ").apply(lambda s: {x for x in s if x})
A["other_violation"] = fails.apply(lambda s: bool(s - CARBON))
A["energy_ok"] = pd.to_numeric(A.Energy_balance_error_pct, errors="coerce") - 1.0 <= 0
acp, aca = pd.to_numeric(A.aC_prereformer, errors="coerce"), pd.to_numeric(A.aC_anode_inlet, errors="coerce")
A["aC_max"] = np.maximum(acp, aca)
base = A.eval_ok & ~A.other_violation & A.energy_ok
for L in (0.95, 0.50):
    A[f"feasible_aC{int(L * 100):03d}"] = base & (acp <= L) & (aca <= L)
own = np.where(A.campaign == "production", A.feasible_aC095, A.feasible_aC050)
mism = int((own != A.Feasible.astype(str).str.lower().eq("true")).sum())
check("feasibility_rederivation", mism == 0, f"re-derived feasibility vs archived Feasible flag: {mism} mismatches")
A["valid"] = A.row_valid & A.ident_ok
LOG["invalid_rows_removed"] = int((~A.valid).sum())

# ---- duplicates
E = A[A.valid & A.feasible_aC095].copy()
E["dup_key"] = E[XC].round(10).astype(str).agg("|".join, axis=1) + "|" + E.Fuel + "|" + E.Arch
E["camp_order"] = E.campaign.map({"production": 0, "conservative": 1})
E = E.sort_values(["camp_order", "run", "row_in_run"])
dup = E.duplicated("dup_key", keep="first"); LOG["duplicate_rows_removed"] = int(dup.sum())
E = E[~dup].reset_index(drop=True)
LOG["eligible_aC095"] = int(len(E)); LOG["eligible_aC050"] = int(E.feasible_aC050.sum())
check("eligible_counts", (LOG["invalid_rows_removed"], LOG["duplicate_rows_removed"], LOG["eligible_aC095"], LOG["eligible_aC050"]) == (148, 703, 312383, 145976),
      f"invalid {LOG['invalid_rows_removed']}, duplicates {LOG['duplicate_rows_removed']}, eligible a_C<=0.95 {LOG['eligible_aC095']}, a_C<=0.50 {LOG['eligible_aC050']} "
      "(published: 148 / 703 / 312,383 / 145,976)")

# ---- economics (original convention must reproduce the archive; I1 is the final convention)
drop = {"campaign", "run", "seed", "row_in_run", "row_valid", "ident_ok", "eval_ok", "other_violation", "energy_ok", "aC_max", "feasible_aC095",
        "feasible_aC050", "valid", "dup_key", "camp_order"}
rec_cols = [c for c in A.columns if not c.startswith("econ_") and c not in drop]
t0 = time.time(); LO = np.empty(len(E)); L1 = np.empty(len(E)); I1 = np.empty(len(E))
for i, row in enumerate(E[rec_cols].to_dict("records")):
    rr = {k: v for k, v in row.items() if not (isinstance(v, float) and math.isnan(v))}
    LO[i] = EC.economics(data, rr)["LCOE_USD_kWh"]
    e1 = EC.economics(data, rr, {"Installed_cost_multiplier": 1.0}); L1[i] = e1["LCOE_USD_kWh"]; I1[i] = e1["Annual_emissions_tCO2_y"] / e1["Annual_energy_kWh_y"]
LOG["economics_s"] = round(time.time() - t0, 1)
d0 = float(np.max(np.abs(LO / E.econ_LCOE_USD_kWh.values - 1)))
check("original_LCOE_reproduces_archive", d0 < 1e-12, f"max rel. diff {d0:.1e} over {len(E)} evaluations ({LOG['economics_s']} s)")
dext = float(np.max(np.abs(L1 - LO)[E.Arch.values == "EXT"]))
check("I1_leaves_EXT_unchanged", dext == 0.0, f"max |LCOE I1 - original| for external-O2 plants {dext}")

# ---- fronts and comparison with the published summary
pub = pd.read_csv(FF / "S29_final_front_summary.csv"); pub = pub[pub.economics == "I1"]
rows = []
for lim, L, rlab, RJ in (("aC095", 0.95, "fixed_production", REF), ("aC050", 0.50, "fixed_production", REF),
                         ("aC050", 0.50, "constraint_consistent_aC050", REF50)):
    for arch in ARCHS:
        for fuel in FUELS:
            m = ((E.Arch == arch) & (E.Fuel == fuel) & (E.feasible_aC095 if lim == "aC095" else E.feasible_aC050)).values
            e = E.eta_el_net.values[m].astype(float); R = RJ[fuel]["primary"]
            den = R["I_gross_t_kWh"] - I1[m]; c = np.where(den > 1e-15, (L1[m] - R["LCOE_USD_kWh"]) / np.where(den > 1e-15, den, 1.0), np.inf)
            fr = front(e, c); k = fr[knee(e[fr], c[fr])]
            sub = E[m].reset_index(drop=True)
            rows.append(dict(front=lim, reference=rlab, Fuel=fuel, Arch=arch, n_eligible=int(m.sum()), n_front=len(fr), max_eta=float(e[fr].max()),
                             min_CCA=float(c[fr].min()), knee_eta=float(e[k]), knee_CCA=float(c[k]), knee_run=sub.run.values[k],
                             knee_row_in_run=int(sub.row_in_run.values[k])))
R_ = pd.DataFrame(rows); R_.to_csv(OUT / "rederived_front_summary.csv", index=False)
mm = R_.merge(pub, on=["front", "reference", "Fuel", "Arch"], suffixes=("", "_pub"))
num = ["max_eta", "min_CCA", "knee_eta", "knee_CCA"]
dnum = float(max((mm[c] - mm[c + "_pub"]).abs().div(mm[c + "_pub"].abs()).max() for c in num))
same = bool((mm.n_eligible == mm.n_eligible_pub).all() and (mm.n_front == mm.n_front_pub).all() and (mm.knee_run == mm.knee_run_pub).all()
            and (mm.knee_row_in_run == mm.knee_row_in_run_pub).all())
check("fronts_match_published", len(mm) == 18 and same and dnum < 1e-12,
      f"18 fronts: eligible/front counts and knee designs identical: {same}; max rel. diff of extremes and knees {dnum:.1e}")

# ---- supplementary archive re-selections (publication Tables T08/T09; supplementary Tables S17b and S18)
def summ(m, R):
    e = E.eta_el_net.values[m].astype(float)
    den = R["I_gross_t_kWh"] - I1[m]; c = np.where(den > 1e-15, (L1[m] - R["LCOE_USD_kWh"]) / np.where(den > 1e-15, den, 1.0), np.inf)
    fr = front(e, c); k = fr[knee(e[fr], c[fr])]; sub = E[m].reset_index(drop=True)
    return dict(n_eligible=int(m.sum()), n_front=len(fr), max_eta=float(e[fr].max()), min_CCA=float(c[fr].min()), knee_eta=float(e[k]),
                knee_CCA=float(c[k]), knee_source=f"{sub.run.values[k]} row {int(sub.row_in_run.values[k])}")


TH, UF = [], []
for arch in ARCHS:
    for fuel in FUELS:
        b = ((E.Arch == arch) & (E.Fuel == fuel)).values; R = REF[fuel]["primary"]
        for L in (0.95, 0.90, 0.80, 0.70, 0.50):
            TH.append(dict(carbon_limit=L, Fuel=fuel, Arch=arch, **summ(b & (E.aC_max.values <= L + 1e-12), R)))
        for U in (0.90, 0.85, 0.80):
            UF.append(dict(U_f_max=U, Fuel=fuel, Arch=arch, **summ(b & E.feasible_aC095.values & (E.x_U_f.values <= U + 1e-12), R)))
for name, rows_, key, fn in (("carbon_limit", TH, "carbon_limit", "S29_reselection_carbon_limits_I1.csv"), ("U_f_limit", UF, "U_f_max", "S29_reselection_Uf_limits_I1.csv")):
    D = pd.DataFrame(rows_); D.to_csv(OUT / f"rederived_reselection_{name}.csv", index=False)
    P = pd.read_csv(FF / fn)
    mm = D.merge(P, on=[key, "Fuel", "Arch"], suffixes=("", "_pub"))
    same = bool(len(mm) == len(D) == len(P) and (mm.n_eligible == mm.n_eligible_pub).all() and (mm.n_front == mm.n_front_pub).all()
                and (mm.knee_source == mm.knee_source_pub).all())
    dn = float(max((mm[c] - mm[c + "_pub"]).abs().div(mm[c + "_pub"].abs()).max() for c in ("max_eta", "min_CCA", "knee_eta", "knee_CCA")))
    check(f"reselection_{name}_matches_published", same and dn < 1e-12,
          f"{len(D)} re-selections ({fn}): counts and knee designs identical: {same}; max rel. diff {dn:.1e}")

json.dump(LOG, open(OUT / "rederive_log.json", "w"), indent=2)
print("FAILED:" if FAIL else "ALL PASS", FAIL)
sys.exit(1 if FAIL else 0)
