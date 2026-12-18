#!/usr/bin/env python3
"""Single entry point: verify and reproduce the SOFC-OTM-CCS V1.1.0 results archived in this repository.

    python scripts/reproduce.py all              # lightweight verification (about 2-4 min on a laptop CPU)
    python scripts/reproduce.py <command> [...]  # one step

Lightweight commands (no download, no optimisation; run in this order by `all`):
  check        Python/package versions, frozen-model manifest (13 files), repository SHA256SUMS
  smoke        re-simulate the 3 fixed no-capture references, the methane OTM knee and 3 screening cases
  baseline     re-simulate the 18 baseline cases (C0-C4, C2_AIR_SENS): all model outputs and LCOE by convention
  knees        re-simulate all 12 final knees: Table 6 quantities and I1 LCOE/CCA; cost-term reconstruction
  fronts       published front points: carbon-limit feasibility, non-dominance, knee reproduction, counts
  tables       publication tables against their source data
  uncertainty  final-design Monte Carlo statistics recomputed from the archived samples
  screening    900-case screen: status counts and carbon-limit sensitivity
Optional commands:
  figures      regenerate the numerical figures from repository data (scripts/make_figures.py)
  reforming    restricted AGH subset MAE; needs the AGH deposit file (doi:10.58032/AGH/MVAWHO), --agh-file
  archives     verify the raw optimisation archives of the release asset (--assets DIR); --rederive recomputes the fronts
  uqcaches     re-assemble Morris, Sobol and Monte Carlo results from the uncertainty-caches release asset (--assets DIR)
  full         print (do not run) the commands for complete re-execution of the campaigns

Every check is written to verification_output/verification_summary.csv (status PASS / FAIL / NOT RUN).
The exit code is 1 if any executed check fails."""
from __future__ import annotations
import argparse, csv, hashlib, json, math, os, platform, shutil, subprocess, sys, time
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "model"
FF = ROOT / "results" / "optimization" / "final_fronts"
TAB = ROOT / "publication" / "tables"
OUT = ROOT / "verification_output"
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(k, "1")
PINS = {"numpy": "2.2.6", "scipy": "1.15.2", "pandas": "2.3.3", "cantera": "3.1.0", "CoolProp": "6.7.0", "pymoo": "0.6.2",
        "SALib": "1.5.2", "openpyxl": "3.1.5"}
I1 = {"Installed_cost_multiplier": 1.0}          # final reporting convention: no OTM-specific installation multiplier
RESULTS: list[dict] = []


def record(test, ok, detail, value=None, tol=None, status=None):
    st = status or ("PASS" if ok else "FAIL")
    RESULTS.append(dict(test=test, status=st, value="" if value is None else value, tolerance="" if tol is None else tol, detail=detail))
    print(f"  [{st:7s}] {test}: {detail}", flush=True)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rel(a, b, floor=1e-12):
    return abs(a - b) / max(abs(b), floor)


# ------------------------------------------------------------------ model access
_M = {}


def model():
    if not _M:
        sys.path.insert(0, str(MODEL))
        import run_campaign as RC                     # frozen driver; loads the V8 workbook through the V1.0.8 loader
        data, PL, EC = RC.ctx()
        _M.update(RC=RC, data=data, PL=PL, EC=EC, REF=json.loads((MODEL / "reference_plants.json").read_text()))
    return _M


def simulate(fuel, arch, x, aC_limit=0.95):
    """Simulate one fixed design with the frozen model (capture plant: OTM -> C4, EXT -> C1R; C0 = no capture)."""
    m = model(); PL, RC = m["PL"], m["RC"]
    kw = {k: float(v) for k, v in x.items()}
    kw["aC_max_allowed"] = aC_limit
    if arch == "EXT":
        kw.update(T_OTM_C=900.0, P_OTM_feed_bar=1.0, P_OTM_sweep_bar=1.0)
    if arch == "C0":
        kw["r_CO2"] = 0.0
    cfg = {"OTM": "C4", "EXT": "C1R", "C0": "C0"}[arch]
    return PL.simulate(m["data"], PL.Inputs(fuel=fuel, config=cfg, **RC._inp_kw(PL, kw)))


def econ_i1(fuel, r):
    m = model(); e = m["EC"].economics(m["data"], r, I1); R = m["REF"][fuel]["primary"]
    return e, m["RC"].cca_vs(e, R["LCOE_USD_kWh"], R["I_gross_t_kWh"], "gross")


def design_rows():
    import pandas as pd
    d = pd.read_csv(FF / "designs_final_knees_and_refs.csv")
    xs = [c for c in d.columns if c.startswith("x_")]
    return [(r["design_id"], r["Fuel"], r["Arch"], {c[2:]: r[c] for c in xs if pd.notna(r[c])}) for r in d.to_dict("records")]


# ------------------------------------------------------------------ commands
def cmd_check(a):
    print("check: environment and integrity")
    record("python_version", sys.version_info[:2] >= (3, 10), f"Python {platform.python_version()} on {platform.system()} {platform.machine()}")
    for pkg, pin in PINS.items():
        try:
            v = metadata.version(pkg)
            record(f"package_{pkg}", True, f"{v} (pinned {pin})" + ("" if v == pin else " - differs from the pinned version"),
                   status="PASS" if v == pin else "WARN")
        except metadata.PackageNotFoundError:
            record(f"package_{pkg}", False, f"not installed (pinned {pin})")
    lines = [l for l in (MODEL / "FROZEN_MANIFEST_V1_1_0_revA.sha256").read_text().splitlines() if l.strip()]
    bad = [p for h, p in (l.split(None, 1) for l in lines) if sha(MODEL / p.strip().lstrip("*")) != h]
    record("frozen_model_manifest", not bad, f"{len(lines) - len(bad)}/{len(lines)} frozen V1.1.0 files match FROZEN_MANIFEST_V1_1_0_revA.sha256"
           + (f"; mismatches {bad}" if bad else ""))
    sums = ROOT / "SHA256SUMS.txt"
    if sums.exists():
        entries = [l.split(None, 1) for l in sums.read_text().splitlines() if l.strip()]
        miss = [p.strip() for h, p in entries if not (ROOT / p.strip()).exists()]
        diff = [p.strip() for h, p in entries if (ROOT / p.strip()).exists() and sha(ROOT / p.strip()) != h]
        record("repository_checksums", not miss and not diff, f"{len(entries) - len(miss) - len(diff)}/{len(entries)} files match SHA256SUMS.txt"
               + (f"; missing {miss[:5]}" if miss else "") + (f"; changed {diff[:5]}" if diff else ""))


def cmd_smoke(a):
    import pandas as pd
    print("smoke: fixed references, methane OTM knee and three screening cases")
    m = model()
    for f in ("Methane", "Biogas", "Propane"):
        R = m["REF"][f]["primary"]
        r = simulate(f, "C0", R["x"])
        e = m["EC"].economics(m["data"], r)
        d = max(rel(e["LCOE_USD_kWh"], R["LCOE_USD_kWh"]), rel(r["eta_el_net"], R["eta_el_net"]))
        record(f"smoke_reference_{f}", r["Status"] == "PASS" and d < 1e-6, f"C0 reference re-simulated: LCOE {e['LCOE_USD_kWh']:.6f} USD/kWh, "
               f"eta {100 * r['eta_el_net']:.4f} %, max rel. diff {d:.1e}", d, 1e-6)
    t4 = pd.read_csv(TAB / "T04_final_knee_solutions.csv")
    row = t4[(t4.front == "aC095") & (t4.Fuel == "Methane") & (t4.Arch == "OTM")].iloc[0]
    x = None
    for did, f, ar, xx in design_rows():
        if did == "FINAL095_KNEE_Methane_OTM":
            x = xx
    r = simulate("Methane", "OTM", x); e, cca = econ_i1("Methane", r)
    d = max(rel(100 * r["eta_el_net"], row.eta_net_pct), rel(r["OTM_area_m2"], row.OTM_area_m2), rel(cca, row.CCA_USD_t_I1))
    record("smoke_methane_OTM_knee", r["Status"] == "PASS" and d < 1e-6, f"eta {100 * r['eta_el_net']:.4f} %, OTM area {r['OTM_area_m2']:.4f} m2, "
           f"CCA(I1) {cca:.4f} USD/t; max rel. diff vs Table T04 {d:.1e}", d, 1e-6)
    sc = pd.read_csv(ROOT / "results/screening/screen900_V110_results.csv", low_memory=False)
    sys.path.insert(0, str(MODEL)); import run_campaign as RC
    design = m["data"].sheets["11_Simulation_Design"].dropna(subset=["Case_ID"]).set_index("Case_ID")
    for cid in ("MET-0050", "BIO-0120", "PRO-0200"):
        out = RC._screen_one(design.loc[cid].to_dict() | {"Case_ID": cid})
        ref = sc[sc.Case_ID == cid].iloc[0]
        same = out["Status"] == ref.Status
        d = rel(out.get("eta_el_net", float("nan")), float(ref.eta_el_net)) if pd.notna(ref.eta_el_net) else 0.0
        record(f"smoke_screen_{cid}", same and (d < 1e-6 or math.isnan(d)), f"status {out['Status']} (archived {ref.Status}), eta rel. diff {d:.1e}", d, 1e-6)

# Solver diagnostics. Cantera Solution objects are reused between calls (model/sofc_v110/thermo.py) and equilibrium starts from
# the previous state, so iteration counts and near-zero closure residuals depend on the evaluation order; physical outputs do not.
SOLVER_COUNTERS = {"OMR_evals", "AOGR_iterations", "Runtime_s", "g_omr_convergence"}
SOLVER_RESIDUALS = {"Max_element_error_pct", "Energy_residual_kW", "Energy_balance_error_pct", "Mass_balance_error_pct",
                    "Residual_combustible_fraction", "g_residual_combustibles", "Cascade_closure_kW"}


def is_residual(k):
    """Closure residuals (element, mass and energy balance errors): near zero, compared in absolute terms."""
    kl = k.lower()
    return k in SOLVER_RESIDUALS or "err_pct" in kl or "error_pct" in kl or "residual" in kl or "closure" in kl


def cmd_baseline(a):
    import pandas as pd
    print("baseline: 18 baseline cases re-simulated with the frozen model (manuscript Tables 4(a), 4(b); Figs. 5, 6)")
    m = model(); PL, EC, data = m["PL"], m["EC"], m["data"]
    from extensions import air_sens_plant as AS       # C2_AIR_SENS driver extension (frozen files unchanged)
    rec = float(data.model_value("OTM-010"))            # nominal O2 recovery of the compressed-air feed (0.75)
    B = pd.read_csv(ROOT / "results/baseline/baseline_18case_V110_full.csv", low_memory=False)
    E = pd.read_csv(ROOT / "results/baseline/baseline_economics_by_convention.csv").set_index(["Case_ID", "Scenario"])
    worst_all, n_fields, rows = 0.0, 0, []
    # relative difference with a floor at 0.1 % of each output's largest magnitude over the 18 cases, so that physically
    # near-zero values (e.g. residual uncaptured CO2 of 1e-9 kg/s at ~100 % capture) are not judged on solver noise
    scale = {c: float(B[c].abs().max()) for c in B.select_dtypes("number").columns}
    for b in B.to_dict("records"):
        inp = PL.Inputs(fuel=b["Fuel"], config=b["Configuration"], T_SOFC_C=800.0, P_sys_bar=1.5, S_C=2.0, U_f=0.82, j_A_cm2=0.45,
                        T_pre_C=650.0, r_AOGR=float(b["r_AOGR"]), r_CO2=float(b["r_CO2"]), T_OTM_C=900.0, P_OTM_feed_bar=1.5,
                        P_OTM_sweep_bar=0.5, lambda_excess=0.05)
        r = AS.simulate(data, inp, O2_recovery_target=rec) if b["Configuration"] == "C2_AIR_SENS" else PL.simulate(data, inp)
        flat = {}
        for k, v in r.items():
            if k == "g" and isinstance(v, dict):
                flat.update({f"g_{gk}": gv for gk, gv in v.items()})
            elif not k.startswith("_") and k != "Runtime_s":
                flat[k] = v
        worst, wkey, nf, res_worst = 0.0, "", 0, 0.0
        for k, v in flat.items():
            if k not in b or isinstance(v, (bool, str)) or v is None or k in SOLVER_COUNTERS:
                continue
            try:
                x, y = float(v), float(b[k])
            except (TypeError, ValueError):
                continue
            if math.isnan(x) and math.isnan(y):
                continue
            nf += 1
            if is_residual(k):                         # near-zero closure residuals: absolute comparison
                res_worst = max(res_worst, abs(x - y) if not (math.isnan(x) or math.isnan(y)) else float("inf"))
                continue
            d = abs(x - y) / max(abs(y), 1e-3 * scale.get(k, 0.0), 1e-12) if not (math.isnan(x) or math.isnan(y)) else float("inf")
            if d > worst:
                worst, wkey = d, k
        econ = {}
        for scen, over in (("ORIGINAL", None), ("I1", I1)):
            e = EC.economics(data, r, over)
            econ[scen] = rel(1000 * e["LCOE_USD_kWh"], float(E.loc[(b["Case_ID"], scen), "LCOE_USD_MWh"]))
        ok = r["Status"] == b["Status"] and worst <= 1e-6 and res_worst <= 1e-6 and max(econ.values()) <= 1e-6
        worst_all, n_fields = max(worst_all, worst, *econ.values()), n_fields + nf
        rows.append(dict(Case_ID=b["Case_ID"], Fuel=b["Fuel"], Configuration=b["Configuration"], Status=r["Status"], eta_pct=100 * r["eta_el_net"],
                         n_fields=nf, worst_rel_diff=worst, worst_field=wkey, residual_abs_diff=res_worst, LCOE_I1_rel_diff=econ["I1"], LCOE_ORIGINAL_rel_diff=econ["ORIGINAL"]))
        record(f"baseline_{b['Case_ID']}", ok, f"{b['Fuel']} {b['Configuration']}: {r['Status']}, eta {100 * r['eta_el_net']:.4f} %; {nf} outputs, "
               f"max rel. diff {worst:.1e} ({wkey}); closure residuals abs. diff {res_worst:.1e}; LCOE I1/ORIGINAL rel. diff "
               f"{econ['I1']:.1e}/{econ['ORIGINAL']:.1e}", worst, 1e-6)
    OUT.mkdir(parents=True, exist_ok=True); pd.DataFrame(rows).to_csv(OUT / "baseline_reproduction.csv", index=False)
    record("baseline_all", all(r_["worst_rel_diff"] <= 1e-6 for r_ in rows) and len(rows) == 18,
           f"18 cases, {n_fields} archived outputs compared; worst relative difference {worst_all:.1e} (solver counters and run time "
           f"excluded; closure residuals compared in absolute terms; floor 0.1 % of each output's range)", worst_all, 1e-6)


def cmd_knees(a):
    import pandas as pd
    print("knees: 12 final knees re-simulated (Table 6 quantities, I1 economics, cost terms)")
    t4 = pd.read_csv(TAB / "T04_final_knee_solutions.csv"); t20 = pd.read_csv(TAB / "T20_final_knee_cost_terms.csv")
    kn = pd.read_csv(FF / "S29_final_knees.csv"); kn = kn[(kn.economics == "I1") & (kn.reference == "fixed_production")]
    kd = pd.read_csv(ROOT / "results/diagnostics/knee_details/knee_details.csv").set_index("design_id")
    rows, worst, worst_round = [], 0.0, 0.0
    for did, fuel, arch, x in design_rows():
        if arch == "C0":
            continue
        front = "aC095" if did.startswith("FINAL095") else "aC050"
        t0 = time.time(); r = simulate(fuel, arch, x, 0.95 if front == "aC095" else 0.50); e, cca = econ_i1(fuel, r)
        area = r.get("OTM_area_m2", 0.0) or 0.0
        # (1) full precision: archive record of the knee (computed in the optimisation run) and the knee-detail re-simulation
        ar = kn[(kn.front == front) & (kn.Fuel == fuel) & (kn.Arch == arch)].iloc[0]; de = kd.loc[did]
        full = {"eta (archive)": (r["eta_el_net"], ar.eta_net), "CCA I1 (archive)": (cca, ar.CCA_USD_t), "LCOE I1 (archive)": (1000 * e["LCOE_USD_kWh"], ar.LCOE_USD_MWh),
                "aC pre-reformer (archive)": (r["aC_prereformer"], ar.aC_prereformer), "aC anode inlet (archive)": (r["aC_anode_inlet"], ar.aC_anode_inlet),
                "OTM area (archive)": (area, ar.OTM_area_m2), "plant capture (archive)": (r["Plant_capture"], ar.Plant_capture),
                "heat recovered (details)": (r["Heat_recovered_kW"], de.Heat_recovered_kW), "QC_min (details)": (r["QC_min_kW"], de.QC_min_kW),
                "supplementary fuel (details)": (r["Supplementary_fuel_LHV_kW"], de.Supplementary_fuel_LHV_kW),
                "dry CO2 purity (details)": (r["Dry_CO2_purity"], de.Dry_CO2_purity)}
        d = {k: (abs(v - p) if abs(p) < 1e-9 else rel(v, p)) for k, (v, p) in full.items()}
        worst = max(worst, max(d.values()))
        # (2) published Table T04 is rounded: check rounding consistency only
        pub = t4[(t4.front == front) & (t4.Fuel == fuel) & (t4.Arch == arch)].iloc[0]
        comp = {"eta_net_pct": 100 * r["eta_el_net"], "OTM_area_m2": area, "aC_prereformer": r["aC_prereformer"], "aC_anode_inlet": r["aC_anode_inlet"],
                "supplementary_fuel_kW": r["Supplementary_fuel_LHV_kW"], "heat_recovered_kW": r["Heat_recovered_kW"], "QC_min_kW": r["QC_min_kW"],
                "plant_capture_pct": 100 * r["Plant_capture"], "dry_CO2_purity_pct": 100 * r["Dry_CO2_purity"], "LCOE_USD_kWh_I1": e["LCOE_USD_kWh"],
                "CCA_USD_t_I1": cca}
        dr = max(abs(v - pub[k]) / max(1e-4 * abs(pub[k]), 5e-5) for k, v in comp.items())
        worst_round = max(worst_round, dr)
        # cost-term reconstruction (I1)
        terms = ["Annualized_CAPEX_USD_y", "Annualized_replacement_USD_y", "Fixed_OM_USD_y", "Variable_OM_USD_y", "Fuel_cost_USD_y", "Water_cost_USD_y",
                 "CO2_TS_cost_USD_y", "O2_supply_cost_USD_y"]
        sum_err = abs(sum(e[t] for t in terms) - e["Annual_cost_USD_y"]); om = e["Fixed_OM_USD_y"] / e["CAPEX_USD"]
        c20 = t20[(t20.front == front) & (t20.Fuel == fuel) & (t20.Arch == arch) & (t20.economics == "I1")]
        capex_d = rel(e["CAPEX_USD"] / 1000, c20.CAPEX_kUSD.iloc[0]) if len(c20) else float("nan")
        rows.append(dict(design_id=did, status=r["Status"], runtime_s=round(time.time() - t0, 1), max_rel_diff_full_precision=max(d.values()),
                         worst_quantity=max(d, key=d.get), T04_rounding_ratio=dr, fixed_OM_over_CAPEX=om, cost_terms_sum_error_USD_y=sum_err,
                         CAPEX_rel_diff_vs_T20=capex_d, **{f"repro_{k}": v for k, v in comp.items()}))
        ok = (max(d.values()) < 1e-6 and dr <= 1.0 and r["Status"] == "PASS" and abs(om - 0.035) < 1e-12 and sum_err < 1e-6
              and (math.isnan(capex_d) or capex_d < 1e-6))
        record(f"knee_{did}", ok, f"{r['Status']}; eta {comp['eta_net_pct']:.4f} %, area {area:.3f} m2, LCOE {comp['LCOE_USD_kWh_I1']:.5f}, CCA {cca:.3f}; "
               f"max rel. diff vs full-precision records {max(d.values()):.1e} ({max(d, key=d.get)}); T04 rounding consistent: {dr <= 1.0}; "
               f"fixed O&M {100 * om:.4f} % of CAPEX; CAPEX vs T20 {capex_d:.1e}", max(d.values()), 1e-6)
    OUT.mkdir(parents=True, exist_ok=True); pd.DataFrame(rows).to_csv(OUT / "knees_reproduction.csv", index=False)
    record("knees_all", worst < 1e-6 and worst_round <= 1.0, f"12 knees: worst relative difference against the full-precision records {worst:.1e}; "
           f"published Table T04 consistent with its rounding (worst ratio {worst_round:.2f} of the rounding allowance)", worst, 1e-6)


def _front(e, c):
    import numpy as np
    from pymoo.util.nds.non_dominated_sorting import NonDominatedSorting
    F = np.column_stack([-e, c]); ok = np.isfinite(F).all(1); idx = np.where(ok)[0]
    nd = idx[NonDominatedSorting().do(F[ok], only_non_dominated_front=True)]
    return nd[np.argsort(-e[nd])]


def _knee(e, c):
    """Knee = front point with maximum distance to the line joining the two extremes of the min-max normalised front."""
    import numpy as np
    Z = np.column_stack([-e, c]); lo, hi = Z.min(0), Z.max(0); Z = (Z - lo) / np.where(hi - lo > 0, hi - lo, 1)
    p, q = Z[np.argmin(Z[:, 0])], Z[np.argmin(Z[:, 1])]; u, w = q - p, Z - p
    return int(np.argmax(np.abs(u[0] * w[:, 1] - u[1] * w[:, 0])))


def cmd_fronts(a):
    import numpy as np, pandas as pd
    print("fronts: published best-known fronts (archive-derived, I1 economics)")
    fp = pd.read_csv(FF / "S29_final_front_points.csv"); sm = pd.read_csv(FF / "S29_final_front_summary.csv")
    n_dom = n_viol = n_knee_bad = n_sum_bad = 0
    for (front, ref, fuel, arch), g in fp.groupby(["front", "reference", "Fuel", "Arch"]):
        L = 0.95 if front == "aC095" else 0.50
        e, c = g.eta_net.values, g.CCA_USD_t.values
        n_viol += int((np.maximum(g.aC_prereformer, g.aC_anode_inlet) > L + 1e-12).sum())
        n_dom += sum(bool(np.any((e >= e[j]) & (c <= c[j]) & ((e > e[j]) | (c < c[j])))) for j in range(len(e)))
        k = _knee(e, c)
        n_knee_bad += int(not bool(g.is_knee.values[k])) + int(g.is_knee.sum() != 1)
        s = sm[(sm.front == front) & (sm.reference == ref) & (sm.Fuel == fuel) & (sm.Arch == arch) & (sm.economics == "I1")]
        if len(s):
            s = s.iloc[0]
            n_sum_bad += int(max(rel(e.max(), s.max_eta), rel(c.min(), s.min_CCA), rel(e[k], s.knee_eta), rel(c[k], s.knee_CCA)) > 1e-12)
    record("fronts_carbon_limit", n_viol == 0, f"{len(fp)} front points; carbon-activity limit violations: {n_viol}")
    record("fronts_non_dominance", n_dom == 0, f"dominated points within their own front: {n_dom}")
    record("fronts_knee_selection", n_knee_bad == 0, f"knee recomputed (max distance to the extreme-point line, min-max normalised) = flagged knee; mismatches {n_knee_bad}")
    record("fronts_summary_consistency", n_sum_bad == 0, f"max eta, min CCA and knee of every front = S29_final_front_summary.csv; mismatches {n_sum_bad}")
    counts = fp.groupby(["front", "reference"]).size().to_dict()
    exp = {("aC095", "fixed_production"): 1453, ("aC050", "fixed_production"): 1229, ("aC050", "constraint_consistent_aC050"): 1228}
    record("fronts_point_counts", all(counts.get(k) == v for k, v in exp.items()), f"front points by front/reference: {counts}")
    inv = pd.read_csv(FF / "S29_archive_inventory.csv")
    record("fronts_archive_inventory", len(inv) == 60 and int(inv.n_evals.sum()) == 345600,
           f"{len(inv)} optimisation runs, {int(inv.n_evals.sum())} evaluations (48 x 120 per run; seeds {sorted(int(v) for v in inv.seed.unique())})")


def cmd_tables(a):
    import numpy as np, pandas as pd
    print("tables: publication tables against their sources")
    src = pd.read_csv(TAB / "TABLE_SOURCES.csv")
    missing = [t for t in src.table if not (TAB / f"{t}.csv").exists()]
    record("tables_present", not missing, f"{len(src) - len(missing)}/{len(src)} tables listed in TABLE_SOURCES.csv present" + (f"; missing {missing}" if missing else ""))
    sm = pd.read_csv(FF / "S29_final_front_summary.csv"); t3 = pd.read_csv(TAB / "T03_final_fronts_summary_I1.csv")
    s = sm[(sm.economics == "I1") & (sm.reference == "fixed_production")]
    m = t3.merge(s, on=["front", "Fuel", "Arch"], suffixes=("", "_src"))
    cols = ["max_eta", "min_CCA", "knee_eta", "knee_CCA", "knee_LCOE_USD_MWh"]
    d = max(float(np.nanmax(np.abs(m[c] - m[c + "_src"]) / np.maximum(np.abs(m[c + "_src"]), 1e-12))) for c in cols)
    record("table_T03_vs_fronts", len(m) == len(t3) == 12 and d < 1e-4, f"T03 vs S29 summary (12 fronts, {cols}): max rel. diff {d:.1e} (table rounding)", d, 1e-4)
    kn = pd.read_csv(FF / "S29_final_knees.csv"); kn = kn[(kn.economics == "I1") & (kn.reference == "fixed_production")]
    t4 = pd.read_csv(TAB / "T04_final_knee_solutions.csv")
    m = t4.merge(kn, on=["front", "Fuel", "Arch"])
    d = max(float(np.max(np.abs(m.eta_net_pct - 100 * m.eta_net) / (100 * m.eta_net))), float(np.max(np.abs(m.CCA_USD_t_I1 - m.CCA_USD_t) / m.CCA_USD_t)))
    record("table_T04_vs_knees", len(m) == 12 and d < 1e-6, f"T04 (re-simulated knees) vs archive knee records: max rel. diff eta/CCA {d:.1e}", d, 1e-6)
    t13 = pd.read_csv(TAB / "T13_MC_final_knees_corrected.csv"); a3 = pd.read_csv(ROOT / "results/uncertainty/MC_FINAL_feasibility_and_percentiles.csv")
    num = [c for c in t13.columns if c in a3.columns and pd.api.types.is_numeric_dtype(t13[c])]
    d = float(np.nanmax(np.abs(t13[num].values - a3[num].values) / np.maximum(1.0, np.abs(a3[num].values))))
    record("table_T13_vs_MC", t13.shape == a3.shape and d < 1e-4, f"T13 (rounded) vs MC summary: {len(num)} numeric columns, max diff {d:.1e} "
           "(relative to max(1, |value|); table rounding)", d, 1e-4)


def mc_stats(S):
    """Monte Carlo feasibility and percentiles per design (rules of the final corrected re-assembly)."""
    import numpy as np, pandas as pd
    S = S.copy(); S["aC_max"] = np.maximum(S.aC_prereformer, S.aC_anode_inlet)
    other = S.Feasibility_failures.fillna("").str.replace("carbon_activity_pre", "").str.replace("carbon_activity_anode", "").str.replace(";", "").str.strip() != ""
    rows = []
    for (lab, did), g in S.groupby(["design_set", "design_id"], sort=False):
        o = other.loc[g.index]
        f95 = g.Status == "PASS"; f50 = g.Status.isin(["PASS", "INFEASIBLE"]) & ~o & (g.aC_max <= 0.50 + 1e-12)
        row = dict(design_set=lab, design_id=did, n=len(g), P_feasible_aC095=float(f95.mean()), P_feasible_aC050=float(f50.mean()),
                   P_fixed_reference_PASS=float((g.ref_Status == "PASS").mean()))
        for o_ in ("eta", "LCOE", "CCA"):
            v = pd.to_numeric(g[o_], errors="coerce").replace([np.inf, -np.inf], np.nan)
            for nm, msk in (("all", v.notna()), ("feasible_own_limit", v.notna() & (f50 if "conservative" in lab else f95))):
                x = v[msk]
                if len(x):
                    row.update({f"{o_}_{nm}_p05": x.quantile(.05), f"{o_}_{nm}_p50": x.median(), f"{o_}_{nm}_p95": x.quantile(.95)})
        rows.append(row)
    return pd.DataFrame(rows)


def cmd_uncertainty(a):
    import numpy as np, pandas as pd
    print("uncertainty: final-design Monte Carlo statistics from the archived samples")
    S = pd.read_csv(ROOT / "results/uncertainty/MC_samples_final_designs_I1_USD.csv", low_memory=False)
    P = pd.read_csv(ROOT / "results/uncertainty/MC_FINAL_feasibility_and_percentiles.csv")
    R = mc_stats(S); m = R.merge(P, on=["design_set", "design_id"], suffixes=("", "_pub"))
    num = [c for c in R.columns if c not in ("design_set", "design_id") and c + "_pub" in m.columns]
    d = float(np.nanmax([np.nanmax(np.abs(m[c] - m[c + "_pub"])) for c in num]))
    record("uncertainty_MC_recomputed", len(m) == len(P) == 14 and d < 1e-9, f"14 designs x 512 Latin-hypercube samples; {len(num)} statistics; max abs. diff {d:.1e}", d, 1e-9)
    b = R[R.design_id.str.contains("Biogas")][["design_id", "P_feasible_aC095", "P_fixed_reference_PASS"]]
    record("uncertainty_biogas_feasibility", True, "capture-plant vs fixed-reference feasibility (biogas): "
           + "; ".join(f"{r.design_id}: capture {r.P_feasible_aC095:.3f}, reference {r.P_fixed_reference_PASS:.3f}" for r in b.itertuples()), status="INFO")


def cmd_screening(a):
    import numpy as np, pandas as pd
    print("screening: 900 original cases re-run with V1.1.0")
    sc = pd.read_csv(ROOT / "results/screening/screen900_V110_results.csv", low_memory=False)
    js = json.loads((ROOT / "results/screening/S11_summary.json").read_text())
    cnt = sc.Status.value_counts().to_dict()
    record("screening_counts", len(sc) == 900 and cnt == js["status_counts"]["v110"], f"{len(sc)} cases; status counts {cnt} = archived summary")
    ac = np.fmax(pd.to_numeric(sc.aC_prereformer, errors="coerce"), pd.to_numeric(sc.aC_anode_inlet, errors="coerce"))
    tab = sc.assign(pass50=(sc.Status == "PASS") & (ac <= 0.50)).groupby("Fuel").agg(feasible_aC095=("Status", lambda s: int((s == "PASS").sum())),
                                                                                  feasible_aC050=("pass50", "sum")).reset_index()
    OUT.mkdir(parents=True, exist_ok=True); tab.to_csv(OUT / "screening_carbon_limit_sensitivity.csv", index=False)
    record("screening_carbon_limit", True, "feasible cases at a_C <= 0.95 / <= 0.50 (PASS at 0.95 and max a_C <= 0.50): "
           + "; ".join(f"{r.Fuel} {r.feasible_aC095}/{r.feasible_aC050}" for r in tab.itertuples()), status="INFO")


def cmd_figures(a):
    print("figures: regenerating numerical figures from repository data")
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_figures.py"), str(OUT / "figures")], capture_output=True, text=True)
    print(r.stdout[-2000:], r.stderr[-2000:])
    record("figures_regenerated", r.returncode == 0, f"scripts/make_figures.py -> verification_output/figures (exit {r.returncode})")


def cmd_reforming(a):
    import numpy as np, pandas as pd, cantera as ct
    print("reforming: AGH methane steam-reforming subset (equilibrium assumption test)")
    if not a.agh_file or not Path(a.agh_file).exists():
        record("reforming_AGH_subset", False, "needs --agh-file ExperimentalData.tab from doi:10.58032/AGH/MVAWHO (not redistributed here)", status="NOT RUN")
        return
    g = ct.Solution("gri30.yaml")
    ag = pd.read_csv(a.agh_file, sep="\t"); ag.columns = ["T_C", "SC", "NC", "CH4_mol_s", "Ni_g", "H2", "CO", "CH4", "CO2"]
    ag["closure_anomaly"] = (ag[["H2", "CO", "CH4", "CO2"]].sum(axis=1) - 1).abs() > 1e-3
    ag["exact_duplicate"] = ag.duplicated(subset=list(ag.columns[:9]), keep="first")
    xe = []
    for r in ag.itertuples():
        g.TPX = r.T_C + 273.15, 1.01325e5, ({"CH4": 1.0, "H2O": r.SC, "N2": r.NC} if r.NC > 0 else {"CH4": 1.0, "H2O": r.SC})
        g.equilibrate("TP"); c = {s: g.X[g.species_index(s)] for s in ("CO", "CH4", "CO2")}
        xe.append(1 - c["CH4"] / (c["CH4"] + c["CO"] + c["CO2"]))
    ag["X_eq"] = xe; ag["X_meas"] = 1 - ag.CH4 / (ag.CH4 + ag.CO + ag.CO2); ag["abs_err_pp"] = 100 * (ag.X_eq - ag.X_meas).abs()
    v = ag[~ag.closure_anomaly & ~ag.exact_duplicate]
    sub = v[(v.T_C >= 650) & (np.isclose(v.Ni_g, 5.03))]
    record("reforming_AGH_all_valid", len(v) == 109 and abs(v.abs_err_pp.mean() - 57.35) < 0.01, f"{len(v)} closure-qualified, non-duplicate rows: "
           f"methane-conversion MAE {v.abs_err_pp.mean():.2f} pp (reported 57.35)", round(v.abs_err_pp.mean(), 4), 0.01)
    record("reforming_AGH_restricted_subset", len(sub) == 20 and abs(sub.abs_err_pp.mean() - 12.61) < 0.01, f"subset T >= 650 C and 5.03 g Ni (N/C = 0): "
           f"n = {len(sub)}, MAE {sub.abs_err_pp.mean():.3f} pp (reported 12.61)", round(sub.abs_err_pp.mean(), 4), 0.01)


def cmd_archives(a):
    import pandas as pd
    print("archives: raw optimisation archives (release asset)")
    if not a.assets or not Path(a.assets).exists():
        record("archives", False, "needs --assets DIR (extracted release asset SOFC_V110_optimisation_archives.zip)", status="NOT RUN")
        return
    base = Path(a.assets); inv = pd.read_csv(FF / "S29_archive_inventory.csv")
    found = list(base.rglob("all_evaluations.csv")); bysha = {}
    for f in found:
        bysha.setdefault(sha(f), f)
    miss = [r.run for r in inv.itertuples() if r.sha256 not in bysha]
    record("archives_checksums", not miss, f"{len(inv) - len(miss)}/60 archive files match the SHA-256 recorded in S29_archive_inventory.csv"
           + (f"; missing {miss[:6]}" if miss else ""))
    if a.rederive and not miss:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "rederive_fronts.py"), str(base), str(OUT / "rederived_fronts")], text=True)
        record("archives_rederived_fronts", r.returncode == 0, "fronts re-derived from the 60 archives (scripts/rederive_fronts.py); see its output")


def cmd_uqcaches(a):
    import pandas as pd, numpy as np
    print("uqcaches: Morris, Sobol and Monte Carlo re-assembled from archived samples and plant caches (release asset; no model runs)")
    base = Path(a.assets) if a.assets else None
    if base is not None and (base / "SOFC_V110_uncertainty_caches").is_dir():
        base = base / "SOFC_V110_uncertainty_caches"
    if base is None or not (base / "reference_designs_ORIGINAL").is_dir():
        record("uqcaches", False, "extracted asset SOFC_V110_uncertainty_caches not found (use --assets DIR)", status="NOT RUN"); return
    sys.path.insert(0, str(ROOT / "scripts")); import corrected_uq as CU
    A2 = pd.read_csv(ROOT / "results/economics/A2_membrane_cost_currency_resolution.csv")
    mem_usd = float(A2[A2.item == "upper bound"].value_used_USD_m2.iloc[0])
    RD, UNC = ROOT / "results/sensitivity/reference_designs", ROOT / "results/uncertainty"
    S = pd.read_csv(UNC / "MC_samples_final_designs_I1_USD.csv", low_memory=False)
    jobs = [("reference designs, ORIGINAL economics", "reference_designs_ORIGINAL", "ORIGINAL", 1900.0, "reference_designs_ORIGINAL", "ORIGINAL"),
            ("reference designs, final I1/USD economics", "reference_designs_ORIGINAL", "I1", mem_usd, "reference_designs_FINAL_I1_USD", "FINAL_I1_USD"),
            ("new final knees, final economics", "new_final_knees_MC512", "I1", mem_usd, "new_final_knees_MC512/S28_FINAL_I1_USD", None),
            ("conservative knees, final economics", "conservative_knees_FINAL_I1_USD", "I1", mem_usd, "conservative_knees_FINAL_I1_USD", None)]
    for name, src, mult, hi, chk, tag in jobs:
        out = OUT / "uq_reassembled" / f"{src.replace('/', '_')}__{mult}"
        if out.exists():
            shutil.rmtree(out)
        t0 = time.time(); log = CU.reassemble(base / src, out, mult, hi, base / chk, quiet=True)
        dv = [v for v in log["max_abs_diff_vs_check"].values() if isinstance(v, float)]
        d_asset = max(dv) if dv else 0.0
        msgs, d_repo = [], 0.0
        if tag:   # indices published in the repository
            for an, keys in (("Morris", ["design_id", "output", "param"]), ("Sobol", ["design_id", "output", "param"])):
                x = pd.read_csv(out / f"S14_{an}.csv").set_index(keys); y = pd.read_csv(RD / f"{an}_{tag}.csv").set_index(keys).loc[x.index]
                num = [c for c in x.columns if c in y.columns and pd.api.types.is_numeric_dtype(x[c])]
                dd = float(np.nanmax((x[num] - y[num]).abs().values)); d_repo = max(d_repo, dd); msgs.append(f"{an} {len(x)} indices {dd:.1e}")
        allout = pd.read_csv(out / "S14_all_outputs.csv", low_memory=False)
        mc = allout[allout.analysis == "MC"]
        if tag != "ORIGINAL":   # per-sample Monte Carlo file published in the repository (final economics)
            ids = sorted(set(mc.design_id) & set(S.design_id))
            x = mc[mc.design_id.isin(ids)].set_index(["design_id", "row"]).sort_index()
            y = S[S.design_id.isin(ids)].set_index(["design_id", "row"]).sort_index().loc[x.index]
            dd = max(float(np.nanmax(np.abs(x[c].astype(float).values - y[c].astype(float).values) / np.maximum(np.abs(y[c].astype(float).values), 1e-12)))
                     for c in ("eta", "LCOE", "CCA"))
            same_status = bool((x.Status.values == y.Status.values).all())
            d_repo = max(d_repo, dd if same_status else float("inf")); msgs.append(f"MC samples {len(x)} ({len(ids)} designs) rel. {dd:.1e}, status identical {same_status}")
        ok = d_asset <= 1e-9 and d_repo <= 1e-9
        record(f"uqcaches_{src.split('/')[0]}_{mult}", ok, f"{name}: re-assembled in {time.time() - t0:.0f} s; vs archived assembly max abs. diff {d_asset:.1e}; "
               f"vs repository: {'; '.join(msgs) if msgs else 'n/a'}", max(d_asset, d_repo), 1e-9)


def cmd_full(a):
    print(FULL_TEXT)
    record("full_reexecution", True, "commands printed (not executed)", status="INFO")


FULL_TEXT = """Complete re-execution (CPU only; not run by this script). From the repository root:
  cd model
  python run_campaign.py screen --out ../full_run/screen --workers 4                               # 900 cases, ~0.5 h (4 cores)
  python run_campaign.py ref  --fuel Methane --seed 11 --pop 48 --gen 100 --workers 4 --out ../full_run/ref   # reference plants (also Biogas, Propane; seeds 11, 23)
  python run_campaign.py nsga --fuel Methane --arch OTM --seed 11 --pop 48 --gen 120 --cca-ref fixed --tag revA --workers 4 --out ../full_run/production
      # repeat for Fuel in {Methane, Biogas, Propane}, Arch in {OTM, EXT}, seed in {11, 23, 37, 41, 53}   (30 runs; OTM ~3 h each on 4 vCPU)
  python run_campaign.py nsga ... --extra "{\\"aC_max_allowed\\": 0.5}" --tag aC050fixref               # conservative campaign, same 30 combinations
  python s14_uq.py prepare --designs <designs.csv> --out ../full_run/uq --n-mc 512 --morris-r 20 --sobol-n 256
  python s14_uq.py physics --out ../full_run/uq --design-id <id> --workers 4 ; python s14_uq.py assemble --out ../full_run/uq
The archived production runs used exactly these settings (see documentation/REPRODUCIBILITY_MANIFEST.md); the nominal reference
plants are model/reference_plants.json. Expect 1e-8 to 1e-7 relative differences across platforms (documented)."""

COMMANDS = {"check": cmd_check, "smoke": cmd_smoke, "baseline": cmd_baseline, "knees": cmd_knees, "fronts": cmd_fronts, "tables": cmd_tables, "uncertainty": cmd_uncertainty,
            "screening": cmd_screening, "figures": cmd_figures, "reforming": cmd_reforming, "archives": cmd_archives, "uqcaches": cmd_uqcaches, "full": cmd_full}
ALL = ["check", "smoke", "baseline", "knees", "fronts", "tables", "uncertainty", "screening"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commands", nargs="+", choices=list(COMMANDS) + ["all"])
    ap.add_argument("--agh-file", help="AGH deposit file ExperimentalData.tab (for the reforming command)")
    ap.add_argument("--assets", help="folder holding the extracted release asset SOFC_V110_optimisation_archives (archives command)")
    ap.add_argument("--rederive", action="store_true", help="with archives: re-derive all fronts from the 60 raw archives")
    ap.add_argument("--out", help="output folder (default: verification_output/ in the repository)")
    a = ap.parse_args()
    global OUT
    if a.out:
        OUT = Path(a.out).resolve()
    cmds = [c for x in a.commands for c in (ALL if x == "all" else [x])]
    t0 = time.time()
    for c in cmds:
        COMMANDS[c](a)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "verification_summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["test", "status", "value", "tolerance", "detail"]); w.writeheader(); w.writerows(RESULTS)
    n = {s: sum(r["status"] == s for r in RESULTS) for s in ("PASS", "FAIL", "WARN", "INFO", "NOT RUN")}
    print(f"\nsummary: {n}  ({time.time() - t0:.0f} s)  -> {OUT / 'verification_summary.csv'}")
    sys.exit(1 if n["FAIL"] else 0)


if __name__ == "__main__":
    main()
