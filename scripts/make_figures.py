#!/usr/bin/env python3
"""Regenerate the numerical figures from the data in this repository (plotting only; no recomputation of results).

    python scripts/make_figures.py [OUTPUT_DIR] [--tiff]

Writes PNG (600 dpi; also TIFF with --tiff) and one source CSV per figure:
  Fig_B1  baseline net efficiency, C0-C4 and C2_AIR_SENS, V1.1.0 with V1.0.8 markers      (manuscript Fig. 5 content)
  Fig_B2  baseline OTM area and maximum carbon activity                                     (manuscript Fig. 6 content)
  Fig_S1  900-case screen: maximum carbon activity vs dry CO2 purity                         (manuscript Fig. 7 content)
  Fig_F1  best-known fronts, a_C <= 0.95, I1 economics, fixed production reference           (manuscript Fig. 8 content)
  Fig_F2  best-known fronts, a_C <= 0.50                                                     (supplementary Fig. S7 content)
  Fig_F3  Sobol total-order indices at the reference OTM knee designs, original vs corrected (supplementary Table S15 content)
  Fig_M9  Morris mu* and Sobol S_T at the reference OTM knee designs, corrected economics      (manuscript Fig. 9 content)
  Fig_F4  Monte Carlo CCA at every final knee (512 samples each)                             (supplementary Fig. S6 content)
  Fig_F5  heat cascade at the final a_C <= 0.95 OTM knees                                    (supplementary Figs. S1-S3 content)
The manuscript artwork was prepared separately from the same source data; it is not byte-identical to these renderings."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else ROOT / "verification_output" / "figures"
TIFF = "--tiff" in sys.argv
OUT.mkdir(parents=True, exist_ok=True)
FF, UQ, DG = ROOT / "results/optimization/final_fronts", ROOT / "results/uncertainty", ROOT / "results/diagnostics"
FUEL_C = {"Methane": "#257de0", "Biogas": "#f47230", "Propane": "#00b894"}     # validated categorical slots 1-3 (all pairs, CVD-safe)
FUEL_M = {"Methane": "o", "Biogas": "s", "Propane": "^"}
GRAY, INK, INK2 = "#8c8c8c", "#191919", "#666666"
FUELS = ("Methane", "Biogas", "Propane")
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 8.5, "axes.labelsize": 8, "xtick.labelsize": 7.5,
                     "ytick.labelsize": 7.5, "legend.fontsize": 7, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": INK2,
                     "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK, "text.color": INK, "axes.grid": True,
                     "grid.color": "#e6e6e6", "grid.linewidth": 0.5, "legend.frameon": False, "axes.axisbelow": True})


def save(fig, name, data):
    fig.savefig(OUT / f"{name}.png", dpi=600, bbox_inches="tight")
    if TIFF:
        fig.savefig(OUT / f"{name}.tif", dpi=600, bbox_inches="tight", pil_kwargs={"compression": "tiff_lzw"})
    for k, df in data.items():
        df.to_csv(OUT / f"{name}__source_{k}.csv", index=False)
    plt.close(fig); print("saved", name)


# ---------------------------------------------------------------- baseline (18 cases) and screen
B = pd.read_csv(ROOT / "results/baseline/baseline_18case_V110_full.csv", low_memory=False)
CFG = ["C0", "C1", "C2", "C3", "C4", "C2_AIR_SENS"]
L8 = pd.read_csv(ROOT / "legacy/v1.0.8/results/original/tables/Baseline_C0_C4.csv")      # archived V1.0.8 baseline (18 cases)
v8 = L8[["Fuel", "Configuration", "eta_el_net"]].rename(columns={"eta_el_net": "V108"})
fig, ax = plt.subplots(figsize=(7.2, 2.9)); w = 0.26; src = []
for i, fuel in enumerate(FUELS):
    g = B[B.Fuel == fuel].set_index("Configuration").reindex(CFG)
    x = np.arange(len(CFG)) + (i - 1) * w
    ax.bar(x, 100 * g.eta_el_net.values, width=w * 0.92, color=FUEL_C[fuel], label=f"{fuel} (V1.1.0)")
    vv = g.reset_index().merge(v8, on=["Fuel", "Configuration"], how="left")
    ax.plot(x, 100 * pd.to_numeric(vv.V108, errors="coerce").values, FUEL_M[fuel], mfc="white", mec=INK, ms=3.8, mew=0.8, ls="")
    src.append(vv[["Case_ID", "Configuration", "Fuel", "eta_el_net", "V108"]])
ax.plot([], [], "o", mfc="white", mec=INK, ms=3.8, ls="", label="V1.0.8 (archived)")
ax.set_xticks(range(len(CFG))); ax.set_xticklabels(CFG); ax.set_ylabel("Net electrical efficiency, LHV (%)"); ax.grid(axis="x", visible=False)
ax.legend(ncol=4, loc="upper center", bbox_to_anchor=(0.5, 1.16), fontsize=6.6)
save(fig, "Fig_B1_baseline_efficiency", {"cases": pd.concat(src)})

fig, axs = plt.subplots(1, 2, figsize=(7.2, 2.7)); OCFG = ["C2", "C3", "C4", "C2_AIR_SENS"]
for i, fuel in enumerate(FUELS):
    g = B[B.Fuel == fuel].set_index("Configuration")
    x = np.arange(len(OCFG)) + (i - 1) * w
    axs[0].bar(x, g.reindex(OCFG).OTM_area_m2.values, width=w * 0.92, color=FUEL_C[fuel], label=fuel)
    x2 = np.arange(len(CFG)) + (i - 1) * w
    axs[1].bar(x2, np.fmax(g.reindex(CFG).aC_prereformer.values, g.reindex(CFG).aC_anode_inlet.values), width=w * 0.92, color=FUEL_C[fuel])
axs[0].set_xticks(range(len(OCFG))); axs[0].set_xticklabels([c.replace("_AIR_SENS", "\nAIR_SENS") for c in OCFG], fontsize=7); axs[0].set_ylabel("OTM area (m$^2$)"); axs[0].legend()
axs[1].set_xticks(range(len(CFG))); axs[1].set_xticklabels([c.replace("_AIR_SENS", "\nAIR_SENS") for c in CFG], fontsize=7); axs[1].set_ylabel("max. carbon activity a$_C$ (-)")
axs[1].axhline(0.95, color=INK2, lw=0.7, ls="--"); axs[1].text(5.45, 0.96, "a$_C$ = 0.95", ha="right", fontsize=6.3, color=INK2)
for a_ in axs:
    a_.grid(axis="x", visible=False)
fig.tight_layout()
save(fig, "Fig_B2_baseline_OTM_area_carbon_activity", {"cases": B[["Case_ID", "Fuel", "Configuration", "OTM_area_m2", "aC_prereformer", "aC_anode_inlet"]]})

S = pd.read_csv(ROOT / "results/screening/screen900_V110_results.csv", low_memory=False)
S["aC_max"] = np.fmax(pd.to_numeric(S.aC_prereformer, errors="coerce"), pd.to_numeric(S.aC_anode_inlet, errors="coerce"))
S["purity"] = pd.to_numeric(S.Dry_CO2_purity, errors="coerce")
fig, axs = plt.subplots(1, 3, figsize=(7.4, 2.6), sharey=True)
for ax, fuel in zip(axs, FUELS):
    g = S[S.Fuel == fuel]
    ax.scatter(g.aC_max, 100 * g.purity, s=6, marker=FUEL_M[fuel], color=FUEL_C[fuel], lw=0, alpha=0.75)
    ax.axvline(0.95, color=INK2, lw=0.7, ls="--"); ax.axhline(95, color=INK2, lw=0.7, ls=":")
    ax.set_xscale("log"); ax.set_title(f"{fuel} (n = {len(g)}, PASS {int((g.Status == 'PASS').sum())})"); ax.set_xlabel("max. a$_C$ (pre-reformer, anode inlet)")
axs[0].set_ylabel("Dry CO$_2$ purity (%)")
fig.tight_layout()
save(fig, "Fig_S1_screen_carbon_activity_vs_purity", {"cases": S[["Case_ID", "Fuel", "Status", "aC_max", "purity"]]})

# ---------------------------------------------------------------- final fronts and knees (I1 economics, fixed production reference)
FP = pd.read_csv(FF / "S29_final_front_points.csv"); KN = pd.read_csv(FF / "S29_final_knees.csv")
V53 = pd.read_csv(ROOT / "results/optimization/original_campaign/production_S13_architecture_summary.csv")


def fronts_fig(lim, name, title_lim, overlay):
    fp = FP[(FP.front == lim) & (FP.economics == "I1") & (FP.reference == "fixed_production")]
    kn = KN[(KN.front == lim) & (KN.economics == "I1") & (KN.reference == "fixed_production")]
    fig, axs = plt.subplots(1, 3, figsize=(7.4, 2.9), sharey=True)
    for ax, fuel in zip(axs, FUELS):
        for arch, ls, fill in (("EXT", "--", "white"), ("OTM", "-", FUEL_C[fuel])):
            g = fp[(fp.Fuel == fuel) & (fp.Arch == arch)].sort_values("eta_net")
            ax.plot(g.eta_net * 100, g.CCA_USD_t, ls, color=FUEL_C[fuel], lw=1.1)
            k = kn[(kn.Fuel == fuel) & (kn.Arch == arch)].iloc[0]
            ax.plot(k.eta_net * 100, k.CCA_USD_t, "o", mfc=fill, mec=FUEL_C[fuel], ms=5.5, mew=1.2, zorder=5)
            yk = 0.95 if arch == "OTM" else 0.87
            ax.plot([0.05], [yk], "o", mfc=fill, mec=FUEL_C[fuel], ms=4.5, mew=1.1, transform=ax.transAxes, clip_on=False)
            ax.text(0.09, yk, f"{'OTM' if arch == 'OTM' else 'external O$_2$'} knee: {k.eta_net*100:.2f} %, {k.CCA_USD_t:.1f} USD/t",
                    transform=ax.transAxes, ha="left", va="center", fontsize=5.9, color=INK)
            if overlay:
                v = V53[(V53.Fuel == fuel) & (V53.Arch == arch)].iloc[0]
                ax.plot(v.knee_eta * 100, v.knee_CCA, "x", color=INK2, ms=4.5, mew=1.0, zorder=6)
        ax.set_title(fuel, color=INK); ax.set_xlabel("Net efficiency, LHV (%)")
    axs[0].set_ylabel("CO$_2$ avoidance cost (USD t$^{-1}$)")
    h = [plt.Line2D([], [], ls="--", color=INK2, label="external O$_2$ (C1R)"), plt.Line2D([], [], ls="-", color=INK2, label="OTM (C4)"),
         plt.Line2D([], [], ls="", marker="o", mfc="white", mec=INK2, ms=4.5, label="final knee")]
    if overlay:
        h.append(plt.Line2D([], [], ls="", marker="x", color=INK2, ms=4.5, label="production-campaign knee (original economics)"))
    fig.legend(handles=h, loc="lower center", ncol=len(h), bbox_to_anchor=(0.5, -0.04), fontsize=6.6)
    fig.suptitle(f"Best-known archive-derived Pareto fronts, {title_lim}, I1 economics, fixed production C0 reference", fontsize=8, color=INK, y=1.02)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    save(fig, name, {"front_points": fp, "knees": kn})


fronts_fig("aC095", "Fig_F1_final_fronts_aC095_I1", "a$_C$ ≤ 0.95", True)
fronts_fig("aC050", "Fig_F2_final_fronts_aC050_I1", "a$_C$ ≤ 0.50", False)

SO = pd.read_csv(ROOT / "results/sensitivity/reference_designs/Sobol_original_vs_corrected.csv"); SO = SO[SO.Arch == "OTM"]
fig, axs = plt.subplots(2, 3, figsize=(7.4, 4.6)); src = []
for i, out in enumerate(("LCOE", "CCA")):
    for j, fuel in enumerate(FUELS):
        ax = axs[i, j]; g = SO[(SO.Fuel == fuel) & (SO.output == out)]
        top = g.assign(m=g[["ST_ORIGINAL", "ST_FINAL"]].max(axis=1)).sort_values("m", ascending=False).head(6).iloc[::-1]
        y = np.arange(len(top))
        ax.barh(y + 0.19, top.ST_ORIGINAL, height=0.36, color=GRAY); ax.barh(y - 0.19, top.ST_FINAL, height=0.36, color=FUEL_C[fuel])
        for yy, a_, b_ in zip(y, top.ST_ORIGINAL, top.ST_FINAL):
            ax.text(max(a_, b_) + 0.015, yy, f"{b_:.3f}", va="center", fontsize=5.8, color=INK)
        ax.set_yticks(y); ax.set_yticklabels(top.param, fontsize=6.4); ax.set_xlim(0, 1.05); ax.grid(axis="y", visible=False)
        ax.set_title(f"{fuel} OTM reference knee: {out}", fontsize=7.6)
        if i == 1:
            ax.set_xlabel("Sobol total-order index S$_T$")
        src.append(top.assign(panel=f"{fuel}_{out}"))
h = [plt.Rectangle((0, 0), 1, 1, color=GRAY, label="original economics"), plt.Rectangle((0, 0), 1, 1, color=INK2, label="corrected: I1 + USD membrane-cost bound (fuel colour)")]
fig.legend(handles=h, loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.02), fontsize=6.8)
fig.tight_layout(rect=(0, 0.04, 1, 1))
save(fig, "Fig_F3_Sobol_ST_original_vs_corrected_OTM_knees", {"indices": pd.concat(src)})

# manuscript Fig. 9 content: Morris mu* (left) and Sobol S_T (right) for LCOE, net efficiency and CCA at the OTM reference knees
MO = pd.read_csv(ROOT / "results/sensitivity/reference_designs/Morris_FINAL_I1_USD.csv"); MO = MO[MO.Arch == "OTM"]
SF = pd.read_csv(ROOT / "results/sensitivity/reference_designs/Sobol_FINAL_I1_USD.csv"); SF = SF[SF.Arch == "OTM"]
fig, axs = plt.subplots(3, 2, figsize=(7.4, 8.2)); src = []
units = {"LCOE": "USD/kWh", "eta": "efficiency, fraction", "CCA": "USD/t CO$_2$"}
names = {"LCOE": "LCOE", "eta": "net electrical efficiency", "CCA": "CO$_2$ avoidance cost"}
for i, out in enumerate(("LCOE", "eta", "CCA")):
    for j, (D, col, lab) in enumerate(((MO, "mu_star", f"Morris $\\mu^*$ ({units[out]})"), (SF, "ST", "Sobol total-order index S$_T$"))):
        ax = axs[i, j]; g = D[D.output == out]
        order = g.groupby("param")[col].max().sort_values(ascending=False).head(7).index[::-1]
        y = np.arange(len(order)); w = 0.26
        for k, fuel in enumerate(FUELS):
            v = g[g.Fuel == fuel].set_index("param").reindex(order)[col].values
            ax.barh(y + (1 - k) * w, v, height=w * 0.92, color=FUEL_C[fuel], label=fuel)
        ax.set_yticks(y); ax.set_yticklabels(order, fontsize=6.4); ax.grid(axis="y", visible=False)
        ax.set_title(f"({'abcdef'[2 * i + j]}) {names[out]}", fontsize=7.8, loc="left"); ax.set_xlabel(lab, fontsize=7)
        if col == "ST":
            ax.set_xlim(0, 1.0)
        src.append(g[g.param.isin(order)][["design_id", "Fuel", "output", "param", col]].rename(columns={col: "value"}).assign(index=col))
h = [plt.Rectangle((0, 0), 1, 1, color=FUEL_C[f], label=f"{f} OTM reference knee") for f in FUELS]
fig.legend(handles=h, loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.01), fontsize=7)
fig.tight_layout(rect=(0, 0.03, 1, 1))
save(fig, "Fig_M9_Morris_Sobol_OTM_reference_knees_corrected", {"indices": pd.concat(src)})

TR = pd.read_csv(UQ / "uncertainty_design_traceability.csv"); MS = pd.read_csv(UQ / "MC_samples_final_designs_I1_USD.csv", low_memory=False)
rows = []
for _, t in TR.iterrows():
    did = t.uncertainty_results_at_this_design.split(" (")[0]; dset = t.uncertainty_results_at_this_design.split("(")[1].split(";")[0].strip()
    v = MS[(MS.design_id == did) & MS.design_set.str.startswith(dset)]
    v = pd.to_numeric(v.CCA, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    rows.append(pd.DataFrame(dict(front=t.front, Fuel=t.Fuel, Arch=t.Arch, design_id=did, CCA=v.values)))
D = pd.concat(rows)
fig, axs = plt.subplots(1, 2, figsize=(7.4, 2.9), sharey=True)
for ax, lim, ttl in zip(axs, ("aC095", "aC050"), ("final knees, a$_C$ ≤ 0.95", "final knees, a$_C$ ≤ 0.50")):
    pos, lab = 0, []
    for fuel in FUELS:
        for arch in ("EXT", "OTM"):
            v = D[(D.front == lim) & (D.Fuel == fuel) & (D.Arch == arch)].CCA.values
            if len(v):
                q = np.percentile(v, [5, 25, 50, 75, 95])
                ax.plot([pos, pos], [q[0], q[4]], color=FUEL_C[fuel], lw=1.0)
                ax.add_patch(plt.Rectangle((pos - 0.28, q[1]), 0.56, q[3] - q[1], fc=(FUEL_C[fuel] if arch == "OTM" else "white"), ec=FUEL_C[fuel], lw=1.0))
                ax.plot([pos - 0.28, pos + 0.28], [q[2], q[2]], color=INK, lw=1.0)
            pos += 1; lab.append(f"{fuel[:3]} {arch}")
    ax.set_xticks(range(len(lab))); ax.set_xticklabels(lab, rotation=30, fontsize=6.6); ax.set_title(ttl); ax.grid(axis="x", visible=False)
axs[0].set_ylabel("CO$_2$ avoidance cost (USD t$^{-1}$)")
fig.text(0.5, -0.06, "Box: 25th-75th percentile; line: median; whiskers: 5th-95th percentile; 512 Latin-hypercube samples per knee, all finite outputs; "
         "I1 economics, USD membrane-cost bound; filled = OTM, open = external O$_2$.", ha="center", fontsize=6.2, color=INK2)
fig.tight_layout()
save(fig, "Fig_F4_MC_CCA_final_knees_corrected", {"samples": D})

cc = pd.read_csv(DG / "heat_integration/S8_composite_curves.csv"); gc = pd.read_csv(DG / "heat_integration/S8_grand_composite.csv")
sm = pd.read_csv(DG / "heat_integration/S8_design_summary.csv"); ids = [f"FINAL095_KNEE_{f}_OTM" for f in FUELS]
fig, axs = plt.subplots(3, 2, figsize=(7.4, 7.2)); HOT, COLD = "#ec4647", "#257de0"
for i, did in enumerate(ids):
    r = sm[sm.design_id == did].iloc[0]; h = cc[(cc.design_id == did) & (cc.kind == "hot")]; c = cc[(cc.design_id == did) & (cc.kind == "cold")]
    ax = axs[i, 0]
    ax.plot(h.Q_kW, h.T_C, color=HOT, lw=1.2, label="hot composite"); ax.plot(c.Q_kW + r.QC_min_kW, c.T_C, color=COLD, lw=1.2, label="cold composite")
    ax.text(0.03, 0.97, f"Q$_{{H,min}}$ {r.QH_min_kW:.1f} kW\nQ$_{{C,min}}$ {r.QC_min_kW:.1f} kW\nΔT$_{{min}}$ {r.dTmin_K:.0f} K", transform=ax.transAxes, va="top",
            ha="left", fontsize=6.3, color=INK2, bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
    ax.set_title(f"({'abc'[i]}1) {r.Fuel} OTM knee: composite curves", fontsize=7.8); ax.set_xlabel("Heat flow (kW)"); ax.set_ylabel("T (°C)")
    g = gc[gc.design_id == did]; ax = axs[i, 1]; ax.plot(g.net_heat_flow_kW, g.T_shifted_C, color=FUEL_C[r.Fuel], lw=1.2)
    ax.set_title(f"({'abc'[i]}2) {r.Fuel} OTM knee: grand composite curve", fontsize=7.8); ax.set_xlabel("Net heat flow (kW)"); ax.set_ylabel("Shifted T (°C)")
hh, ll = axs[0, 0].get_legend_handles_labels(); fig.legend(hh, ll, loc="lower center", ncol=2, fontsize=7, frameon=False)
fig.tight_layout(rect=(0, 0.03, 1, 1))
save(fig, "Fig_F5_heat_cascade_final_OTM_knees", {"composites": cc[cc.design_id.isin(ids)], "grand_composite": gc[gc.design_id.isin(ids)],
                                                  "summary": sm[sm.design_id.isin(ids)]})
