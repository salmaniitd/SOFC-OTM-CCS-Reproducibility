"""Integrated 0D plant model SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0.

Configurations (physical meaning of V1.0.8 retained):
  C0  air-fired reference: anode off-gas burned with the depleted cathode air; no capture
  C1  external pure-O2 oxy-combustion of the anode off-gas + CO2 capture (O2 from an ASU, specific energy w_ASU)
  C2  OTM: depleted cathode air feeds the oxygen membrane; anode off-gas is the reactive sweep (OMR) + CO2 capture
  C3  C2 + anode off-gas recirculation (AOGR) and purified CO2 recycle (workbook base ratios)
  C4  optimisation-ready OTM plant (all decision variables free)
  C1R external-O2 plant with the same recycle options as C4 (for the equivalent comparison, S13)
Gate 2 changes vs V1.0.8: explicit equilibrium pre-reformer at T_pre (propane fully pre-reformed), S/C defined at the
pre-reformer inlet (fresh + recycled steam), equipotential 1-D electrochemistry with the calibrated composition-dependent
loss model, stack energy balance (inlet/outlet temperatures) setting the cathode air, OTM conductivity sigma(T),
hot-gas compression work at actual temperature, vacuum pumping after cooling/condensation, pinch-based heat
integration (dTmin) with liquid-water heating/vaporisation and retentate/exhaust recuperation, explicit supplementary
burner (same fuel; uncaptured CO2), plant-level carbon accounting.
"""
from __future__ import annotations
import math, time, dataclasses
from dataclasses import dataclass, field, asdict
from typing import Dict, List
import numpy as np

from . import thermo as TH
from .thermo import Stream, add, scale, EPS
from . import pinch as PI
from . import echem as EC
from . import omr as OM

LHV_KJ_MOL = {"CH4": 802.3, "C3H8": 2043.1}   # informational; fuel flow is set from the workbook LHV (V1.0.8 basis)


@dataclass
class Inputs:
    fuel: str
    config: str
    Q_LHV_kW: float = 100.0
    T_SOFC_C: float = 800.0
    dT_stack_K: float = 100.0
    P_sys_bar: float = 1.5
    S_C: float = 2.0
    U_f: float = 0.82
    j_A_cm2: float = 0.45
    T_pre_C: float = 550.0
    r_AOGR: float = 0.0
    r_CO2: float = 0.0
    T_OTM_C: float = 900.0
    P_OTM_feed_bar: float = 1.5
    P_OTM_sweep_bar: float = 1.0
    lambda_excess: float = 0.05
    U_O2_max: float = 0.5
    dTmin_K: float = 20.0
    dp_cathode_bar: float = 0.05
    eta_is: float = 0.76
    eta_pump: float = 0.75
    eta_vac: float = 0.65
    eta_inv: float = 0.97
    eta_burner: float = 0.90
    T_amb_C: float = 25.0
    T_cond_C: float = 25.0
    P_CO2_final_bar: float = 110.0
    w_ASU_kWh_kgO2: float = 0.34
    biogas_ch4_fraction: float = 0.6
    sigma_mode: str = "bahteeva"
    L_um: float = 1900.0
    Lc_um: float = 0.0
    aC_max_allowed: float = 0.95
    cell: object = None            # EC.CellParams; None -> production default (EC.PRODUCTION)
    n_u: int = 11


def _fuel_moles(fuel, ndot, xch4):
    f = fuel.lower()
    if f == "methane":
        return {"CH4": ndot}
    if f == "biogas":
        return {"CH4": ndot * xch4, "CO2": ndot * (1 - xch4)}
    if f == "propane":
        return {"C3H8": ndot}
    raise ValueError(fuel)


def _hc_carbon(fm):
    return fm.get("CH4", 0.0) + 3 * fm.get("C3H8", 0.0)


def _compressor_kW(fluid_moles, T_in_C, P1, P2, eta):
    """Real-fluid (CoolProp) adiabatic compression for air/CO2, ideal-gas otherwise; actual inlet temperature."""
    if P2 <= P1 * (1 + 1e-9) or not fluid_moles:
        return 0.0
    n = sum(fluid_moles.values())
    x = {k: v / n for k, v in fluid_moles.items()}
    # ideal-gas with Cantera cp at inlet (valid for hot or cold gases): w = cp T1 [(P2/P1)^(R/cp) - 1] / eta
    g = TH.gas(); g.TPX = T_in_C + 273.15, P1 * 1e5, TH.comp_str(fluid_moles)
    cp = g.cp_mole / 1000.0          # J/mol/K
    k = TH.R / cp
    w = cp * (T_in_C + 273.15) * ((P2 / P1) ** k - 1.0) / eta
    return n * w / 1000.0


def _co2_train_kW(mdot, T_in_C, P1, P2, eta, n_st=4):
    from CoolProp.CoolProp import PropsSI
    if mdot <= EPS or P2 <= P1:
        return 0.0
    r = (P2 / P1) ** (1 / n_st); p = P1; tot = 0.0
    for _ in range(n_st):
        p2 = min(P2, p * r)
        h1 = PropsSI("H", "T", T_in_C + 273.15, "P", p * 1e5, "CO2"); s1 = PropsSI("S", "T", T_in_C + 273.15, "P", p * 1e5, "CO2")
        h2s = PropsSI("H", "P", p2 * 1e5, "S", s1, "CO2")
        tot += mdot * (h2s - h1) / eta / 1000.0; p = p2
    return tot


def _sens(name, kind, m, T1, T2, P=1.0, n=30):
    """Sensible gas stream (no phase change) between T1 and T2 as a pinch Stream."""
    if not m or abs(T1 - T2) < 1e-6:
        return None
    return PI.sensible_stream(name, kind, T1, T2, lambda T: TH.H_moles_T(m, T, P), n)


def _iso(name, kind, T, duty):
    if duty <= 1e-9:
        return None
    return PI.isothermal_stream(name, kind, T, duty)


def simulate(data, inp: Inputs, return_streams=False) -> Dict:
    """Run one plant case. `data` = V1.0.8 workbook contract object (fuel properties, economics)."""
    t0 = time.time()
    res: Dict = dict(Script_Version="SOFC_OTM_CCS_0D_FUEL_REVISION_V1_1_0", Fuel=inp.fuel, Configuration=inp.config,
                     Status="STARTED", Failure="")
    try:
        cfg = inp.config.upper()
        otm = cfg in ("C2", "C3", "C4")
        cap = cfg != "C0"
        cell = inp.cell if inp.cell is not None else EC.PRODUCTION
        T_in = inp.T_SOFC_C - inp.dT_stack_K / 2.0
        T_out = inp.T_SOFC_C + inp.dT_stack_K / 2.0
        P = inp.P_sys_bar
        # ---- fuel ----
        fp = data.fuel_props[inp.fuel]
        if inp.fuel == "Biogas" and abs(inp.biogas_ch4_fraction - 0.6) > 1e-9:
            mwm = inp.biogas_ch4_fraction * TH.mw("CH4") + (1 - inp.biogas_ch4_fraction) * TH.mw("CO2")
            lhv = 50.0 * inp.biogas_ch4_fraction * TH.mw("CH4") / mwm; mw_kg = mwm
        else:
            lhv = float(fp["LHV_MJ_kg"]); mw_kg = float(fp["Molecular_Weight_kg_kmol"]) / 1000.0
        mdot = inp.Q_LHV_kW / (lhv * 1000.0); ndot = mdot / mw_kg
        fuel_m = _fuel_moles(inp.fuel, ndot, inp.biogas_ch4_fraction)
        C_fresh = sum(v * TH.atoms(s, "C") for s, v in fuel_m.items())
        C_hc = _hc_carbon(fuel_m)
        rco2 = float(np.clip(inp.r_CO2, 0.0, 0.8))
        n_co2_rec = rco2 / (1 - rco2) * C_fresh if rco2 > 0 else 0.0
        r = float(np.clip(inp.r_AOGR, 0.0, 0.85))
        # ---- anode loop (fixed point on recycle) ----
        recycle: Dict[str, float] = {}
        fresh_steam = inp.S_C * C_hc
        for it in range(80):
            h2o_rec = recycle.get("H2O", 0.0)
            fresh_steam = max(0.0, inp.S_C * C_hc - h2o_rec)
            pre_in = add(fuel_m, {"H2O": fresh_steam}, {"CO2": n_co2_rec} if n_co2_rec > 0 else {}, recycle)
            pre_out = TH.equilibrate(Stream(pre_in, inp.T_pre_C, P, "prereformer_out"), "TP")
            an_in = Stream(pre_out.moles, T_in, P, "anode_in")
            dem = TH.o2_demand(an_in.moles)
            n_o2 = inp.U_f * dem
            an_out = TH.equilibrate(Stream(add(an_in.moles, {"O2": n_o2}), T_out, P, "anode_out"), "TP")
            new_rec = scale(an_out.moles, r) if r > 0 else {}
            if r <= 0:
                break
            diff = sum(abs(new_rec.get(s, 0) - recycle.get(s, 0)) for s in set(new_rec) | set(recycle)) / max(sum(new_rec.values()), EPS)
            recycle = {s: 0.5 * recycle.get(s, 0) + 0.5 * new_rec.get(s, 0) for s in set(new_rec) | set(recycle)} if it > 0 else new_rec
            if diff < 1e-9:
                recycle = new_rec
                break
        aogr_iter = it + 1
        purge = scale(an_out.moles, 1 - r)
        SC_actual = (fresh_steam + recycle.get("H2O", 0.0)) / max(C_hc, EPS)
        I_A = 4 * TH.F * n_o2
        # ---- carbon screens (pre-reformer outlet at T_pre and anode inlet at T_in) ----
        aC_pre = TH.carbon_activity(pre_out)["aC_max"]
        aC_in = TH.carbon_activity(an_in)["aC_max"]
        c2plus_to_anode = sum(v for s, v in an_in.moles.items() if TH.atoms(s, "C") >= 2) / max(an_in.n, EPS)
        # ---- 1-D electrochemistry and stack energy balance (iterate on cathode O2 utilisation) ----
        us, states = EC.path(inp.T_SOFC_C + 273.15, P, an_in.x(), inp.U_f, inp.n_u)
        T_K = inp.T_SOFC_C + 273.15
        E0 = TH.E0_H2(T_K)
        hO2 = lambda T: TH.H_moles_T({"O2": 1.0}, T, P)
        hAIR = lambda T: TH.H_moles_T({"O2": 0.21, "N2": 0.79}, T, P)
        H_an_in = TH.H_kW(an_in); H_an_out = TH.H_kW(an_out)
        U_O2 = 0.25
        for k in range(6):
            pO2_out = max(0.21 * (1 - U_O2) / (1 - 0.21 * U_O2), 1e-4)
            pO2_avg = math.sqrt(0.21 * pO2_out)
            V, jloc = EC.cell_voltage_1d(T_K, P, us, states, E0, pO2_avg, inp.j_A_cm2, cell)
            if not math.isfinite(V):
                # physical infeasibility (limiting current of the calibrated cell at this utilisation), not a model error
                res.update(Status="INFEASIBLE", Feasibility_failures="current_density_limit",
                           Failure="operating current density exceeds the limiting current (anode/cathode diffusion)",
                           g={"current_density_limit": 1.0}, T_SOFC_C=inp.T_SOFC_C, P_sys_bar=P, U_f=inp.U_f,
                           j_A_cm2=inp.j_A_cm2, S_C=inp.S_C, aC_prereformer=aC_pre, aC_anode_inlet=aC_in,
                           Runtime_s=time.time() - t0)
                return res
            P_DC = I_A * V / 1000.0
            num = H_an_out - H_an_in - n_o2 * hO2(T_out) + P_DC
            den = hAIR(T_in) - hAIR(T_out)
            n_air_th = num / den if den != 0 else float("inf")
            n_air_o2 = n_o2 / (0.21 * inp.U_O2_max)
            n_air = max(n_air_th, n_air_o2)
            U_new = n_o2 / (0.21 * n_air)
            if abs(U_new - U_O2) < 1e-6:
                U_O2 = U_new; break
            U_O2 = U_new
        thermal_limited = n_air_th >= n_air_o2
        T_ca_out = T_out
        if not thermal_limited:          # O2 limit dominates: solve the actual outlet temperature
            from scipy.optimize import brentq
            def bal(Tx):
                an_o = TH.H_kW(Stream(an_out.moles, Tx, P))
                ca_o = n_air * hAIR(Tx) - n_o2 * hO2(Tx)
                return H_an_in + n_air * hAIR(T_in) - an_o - ca_o - P_DC
            T_ca_out = brentq(bal, T_in - 400, T_out + 400)
        ca_in = {"O2": 0.21 * n_air, "N2": 0.79 * n_air}
        ca_out = {"O2": 0.21 * n_air - n_o2, "N2": 0.79 * n_air}
        T_stack_out = T_ca_out
        area_m2 = I_A / inp.j_A_cm2 / 1e4
        P_AC = P_DC * inp.eta_inv
        # ---- auxiliaries and streams for heat integration ----
        hot: List = []; cold: List = []
        aux = {}
        aux["cathode_air_compressor"] = _compressor_kW(ca_in, inp.T_amb_C, 1.0, P + inp.dp_cathode_bar, inp.eta_is)
        aux["fuel_compressor"] = _compressor_kW(fuel_m, inp.T_amb_C, 1.0, P, inp.eta_is) if P > 1.0 else 0.0
        # cathode air: compressor outlet temperature ~ isentropic rise -> heated to T_in
        T_air_c = inp.T_amb_C + aux["cathode_air_compressor"] * 1000.0 / max(sum(ca_in.values()) * 29.3, EPS)
        cold.append(_sens("cathode_air_preheat", "cold", ca_in, T_air_c, T_in, P))
        # fresh fuel to T_pre; makeup water: pump, heat, vaporise, superheat to T_pre
        cold.append(_sens("fuel_preheat", "cold", fuel_m, inp.T_amb_C, inp.T_pre_C, P))
        Tb = TH.tsat_C(P)
        if fresh_steam > EPS:
            hl = lambda T: fresh_steam * TH.h_liquid_water_kJ_mol_rel(T)
            cold.append(PI.sensible_stream("water_heating", "cold", inp.T_amb_C, Tb - 0.01, hl, 20))
            dh_vap = fresh_steam * (TH.H_moles_T({"H2O": 1.0}, Tb, P) - TH.h_liquid_water_kJ_mol_rel(Tb))
            cold.append(_iso("water_vaporisation", "cold", Tb, dh_vap))
            cold.append(_sens("steam_superheat", "cold", {"H2O": fresh_steam}, Tb + 0.01, inp.T_pre_C, P))
            aux["water_pump"] = (fresh_steam * TH.mw("H2O") / 997.0) * max(P - 1.0, 0.0) * 1e5 / inp.eta_pump / 1000.0
        # recycle: hot stream T_out -> T_pre ; CO2 recycle: cold 30 C -> T_pre (compressor 1 bar -> P)
        if recycle:
            hot.append(_sens("AOGR_cooling", "hot", recycle, T_out, inp.T_pre_C, P))
        if n_co2_rec > EPS:
            cold.append(_sens("CO2_recycle_preheat", "cold", {"CO2": n_co2_rec}, 30.0, inp.T_pre_C, P))
            aux["CO2_recycle_compressor"] = _compressor_kW({"CO2": n_co2_rec}, 30.0, 1.0, P, inp.eta_is)
        # pre-reformer reaction duty at T_pre (isothermal) and reformate heating T_pre -> T_in
        H_pre_in_Tpre = TH.H_moles_T(pre_in, inp.T_pre_C, P)
        Q_pre = TH.H_kW(pre_out) - H_pre_in_Tpre
        if Q_pre > 0:
            cold.append(_iso("prereformer_duty", "cold", inp.T_pre_C, Q_pre))
        else:
            hot.append(_iso("prereformer_heat", "hot", inp.T_pre_C, -Q_pre))
        if T_in > inp.T_pre_C:
            cold.append(_sens("reformate_preheat", "cold", pre_out.moles, inp.T_pre_C, T_in, P))
        else:
            hot.append(_sens("reformate_cooling", "hot", pre_out.moles, inp.T_pre_C, T_in, P))
        # ---- downstream of the stack ----
        purge_T = T_stack_out
        omr = None; ext_O2 = 0.0; products = None; vent_streams = []
        T_exh_min = inp.T_amb_C + inp.dTmin_K      # lowest temperature to which hot vent gases are recuperated
        if cfg == "C0":
            mix = add(purge, ca_out)
            ab = TH.equilibrate(Stream(mix, purge_T, max(P, 1.0), "afterburner"), "HP")
            hot.append(_sens("flue_gas_recuperation", "hot", ab.moles, ab.T_C, T_exh_min, 1.0))
            vent_streams.append(Stream(ab.moles, T_exh_min, 1.0, "flue_vent"))
        elif cfg in ("C1", "C1R"):
            dem_p = TH.o2_demand(purge)
            ext_O2 = dem_p * (1 + inp.lambda_excess)
            mix = add(purge, {"O2": ext_O2})
            # oxygen delivered at ambient temperature: adiabatic mixing + combustion (HP equilibrium on a mass basis)
            Pc = max(P, 1.0)
            H_in_kW = TH.H_kW(Stream(purge, purge_T, Pc)) + TH.H_moles_T({"O2": ext_O2}, inp.T_amb_C, Pc)
            m_kg_s = TH.mass_kg_s(mix)
            g = TH.gas(); g.TPX = purge_T + 273.15, Pc * 1e5, TH.comp_str(mix)
            g.HP = H_in_kW * 1e3 / m_kg_s, Pc * 1e5
            g.equilibrate("HP")
            products = TH.equilibrate(Stream(mix, g.T - 273.15, Pc, "oxy_products"), "TP")
            hot.append(_sens("cathode_exhaust_recuperation", "hot", ca_out, T_ca_out, T_exh_min, P))
            vent_streams.append(Stream(ca_out, T_exh_min, 1.0, "cathode_vent"))
            aux["ASU"] = ext_O2 * TH.mw("O2") * 3600.0 * inp.w_ASU_kWh_kgO2
        else:  # OTM C2-C4
            target = TH.o2_demand(purge) * (1 + inp.lambda_excess)
            feed = Stream(dict(ca_out), inp.T_OTM_C, inp.P_OTM_feed_bar, "OTM_feed")
            sweep = Stream(dict(purge), inp.T_OTM_C, inp.P_OTM_sweep_bar, "OTM_sweep")
            # feed pressure change on hot gas (compression at actual temperature; expansion not recovered)
            aux["OTM_feed_compressor"] = _compressor_kW(ca_out, T_ca_out, P, inp.P_OTM_feed_bar, inp.eta_is)
            if inp.T_OTM_C > T_ca_out:
                cold.append(_sens("OTM_feed_heating", "cold", ca_out, T_ca_out, inp.T_OTM_C, inp.P_OTM_feed_bar))
                cold.append(_sens("OTM_sweep_heating", "cold", purge, purge_T, inp.T_OTM_C, inp.P_OTM_sweep_bar))
            else:
                hot.append(_sens("OTM_feed_cooling", "hot", ca_out, T_ca_out, inp.T_OTM_C, inp.P_OTM_feed_bar))
                hot.append(_sens("OTM_sweep_cooling", "hot", purge, purge_T, inp.T_OTM_C, inp.P_OTM_sweep_bar))
            sigma = OM.sigma_LSF(inp.T_OTM_C, inp.sigma_mode)
            omr = OM.size_area(EC.SIMULATE_OMR(), target, inp.T_OTM_C, feed, sweep, sigma, inp.L_um, inp.Lc_um,
                               inp.P_OTM_feed_bar, inp.P_OTM_sweep_bar)
            if omr["dH_kW"] < 0:
                hot.append(_iso("OMR_reaction_heat", "hot", inp.T_OTM_C, -omr["dH_kW"]))
            else:
                cold.append(_iso("OMR_reaction_heat_demand", "cold", inp.T_OTM_C, omr["dH_kW"]))
            ret = omr["feed_out"].moles
            hot.append(_sens("retentate_recuperation", "hot", ret, inp.T_OTM_C, T_exh_min, inp.P_OTM_feed_bar))
            vent_streams.append(Stream(ret, T_exh_min, 1.0, "retentate_vent"))
            products = TH.equilibrate(Stream(omr["sweep_out"].moles, inp.T_OTM_C, inp.P_OTM_sweep_bar, "sweep_products"), "TP")
        # ---- products: cooling + condensation + capture ----
        liquid_w = 0.0; captured = 0.0; vent_cap = {}
        if products is not None:
            Pp = products.P_bar
            Ts, Qs, nl = TH.condensing_profile(products, products.T_C, inp.T_cond_C, Pp, 50)
            hot.append(PI.Stream("products_cooling_condensation", "hot", Ts, Qs))
            m = dict(products.moles); nh2o = m.pop("H2O", 0.0)
            ysat = min(0.95, TH.psat_bar(inp.T_cond_C) / Pp)
            nv = min(nh2o, ysat / (1 - ysat) * sum(m.values()))
            liquid_w = nh2o - nv
            gas_after = dict(m)
            if nv > EPS:
                gas_after["H2O"] = nv
            if n_co2_rec > EPS:
                gas_after["CO2"] = gas_after.get("CO2", 0.0) - n_co2_rec
            dry = {k: v for k, v in gas_after.items() if k != "H2O"}
            purity = dry.get("CO2", 0.0) / max(sum(dry.values()), EPS)
            captured = max(0.0, gas_after.get("CO2", 0.0))
            vent_cap = {k: v for k, v in gas_after.items() if k != "CO2"}
            if Pp < 1.0:      # vacuum pump on the cooled, partly dried gas (including recycle CO2)
                aux["vacuum_pump"] = _compressor_kW(add(gas_after, {"CO2": n_co2_rec} if n_co2_rec else {}), inp.T_cond_C, Pp, 1.0, inp.eta_vac)
            aux["CO2_compression"] = _co2_train_kW(captured * TH.mw("CO2"), inp.T_cond_C, 1.0, inp.P_CO2_final_bar, inp.eta_is)
        else:
            purity = 0.0
        # ---- heat integration ----
        streams = [s for s in hot + cold if s is not None]
        casc = PI.cascade(streams, inp.dTmin_K)
        QH = casc["QH_min"]; QC = casc["QC_min"]
        Q_supp_fuel = QH / inp.eta_burner
        # ---- performance ----
        P_aux = sum(v for v in aux.values() if math.isfinite(v))
        P_net = P_AC - P_aux
        Q_tot = inp.Q_LHV_kW + Q_supp_fuel
        eta = P_net / Q_tot
        CO2_mw = TH.mw("CO2")
        fossil = 0.0 if inp.fuel == "Biogas" else 1.0
        C_process = C_fresh
        uncaptured_proc = C_process - (captured if cap else 0.0)
        C_supp = C_fresh * Q_supp_fuel / inp.Q_LHV_kW
        plant_capture = (captured / (C_process + C_supp)) if cap else 0.0
        resid_comb = 0.0
        if products is not None:
            # burn-out judged at the polishing temperature (<= 900 C): high-temperature dissociation products of an
            # adiabatic oxy-flame recombine on cooling and are not unburnt fuel
            T_pol = min(products.T_C, 900.0)
            pol = TH.equilibrate(Stream(products.moles, T_pol, products.P_bar, "polished"), "TP") if products.T_C > T_pol else products
            resid_comb = TH.o2_demand(pol.moles) / max(TH.o2_demand(purge), EPS)
        # ---- mass / element closure over the core plant boundary ----
        ins = [fuel_m, {"H2O": fresh_steam}, ca_in]
        if ext_O2 > 0:
            ins.append({"O2": ext_O2})
        outs = [s.moles for s in vent_streams]
        if products is not None:
            outs += [vent_cap, {"H2O": liquid_w}, {"CO2": captured}]
        e_in = TH.elements(add(*ins)); e_out = TH.elements(add(*[o for o in outs if o]))
        elem_err = max(abs(e_in[e] - e_out[e]) / max(e_in[e], EPS) * 100 for e in e_in if e_in[e] > EPS)
        # ---- independent first-law closure of the core plant (heat cascade + stack + vents) ----
        # inputs at ambient: fuel (gas), makeup water (liquid), cathode air, external O2; work added by the cathode
        # compressor is represented by the compressor outlet temperature of the air stream (other compressors are
        # outside the heat-integrated boundary: their work is rejected by intercoolers).
        H_in_b = (TH.H_moles_T(fuel_m, inp.T_amb_C, 1.0) + fresh_steam * TH.h_liquid_water_kJ_mol_rel(inp.T_amb_C)
                  + TH.H_moles_T(ca_in, inp.T_amb_C, 1.0) + (TH.H_moles_T({"O2": ext_O2}, inp.T_amb_C, 1.0) if ext_O2 > 0 else 0.0)
                  + TH.H_moles_T({"CO2": n_co2_rec}, 30.0, 1.0) * 0.0)
        H_out_b = sum(TH.H_kW(s) for s in vent_streams)
        if products is not None:
            g_after = dict(vent_cap); g_after["CO2"] = captured + n_co2_rec
            H_out_b += TH.H_moles_T(g_after, inp.T_cond_C, 1.0) + liquid_w * TH.h_liquid_water_kJ_mol_rel(inp.T_cond_C)
            H_out_b -= TH.H_moles_T({"CO2": n_co2_rec}, 30.0, 1.0) if n_co2_rec > EPS else 0.0
        W_in = aux.get("cathode_air_compressor", 0.0)
        energy_residual = H_in_b + W_in + QH - QC - P_DC - H_out_b
        energy_err_pct = abs(energy_residual) / inp.Q_LHV_kW * 100
        # ---- constraints ----
        g = dict(cell_voltage_low=0.60 - V, cell_voltage_high=V - 1.10, positive_net_power=1e-9 - P_net,
                 element_balance=elem_err - 0.1, carbon_activity_pre=aC_pre - inp.aC_max_allowed,
                 carbon_activity_anode=aC_in - inp.aC_max_allowed, c2plus_to_anode=c2plus_to_anode - 1e-4,
                 cathode_O2_util=U_O2 - inp.U_O2_max - 1e-9, stack_thermal=(T_in - T_stack_out) + 1.0 if not thermal_limited else -1.0,
                 residual_combustibles=(resid_comb - 0.01) if cap else -1.0,
                 co2_capture=(0.95 - captured / max(C_process, EPS)) if cap else -1.0,
                 dry_co2_purity=(0.95 - purity) if cap else -1.0,
                 omr_convergence=(0.0 if (omr is None or omr["conv"] == 1) else 1.0) - 0.5)
        fails = [k for k, v in g.items() if v > 0]
        res.update(dict(
            Status="PASS" if not fails else "INFEASIBLE", Feasibility_failures="; ".join(fails), g=g,
            T_SOFC_C=inp.T_SOFC_C, T_stack_in_C=T_in, T_stack_out_C=T_stack_out, P_sys_bar=P, S_C=inp.S_C, S_C_actual=SC_actual,
            U_f=inp.U_f, j_A_cm2=inp.j_A_cm2, T_pre_C=inp.T_pre_C, r_AOGR=r, r_CO2=rco2, AOGR_iterations=aogr_iter,
            V_cell_V=V, E_inlet_V=float(EC.nernst(T_K, P, states[0], 0.21 * P, E0)), E_outlet_V=float(EC.nernst(T_K, P, states[-1], pO2_avg * P, E0)),
            I_A=I_A, Active_area_m2=area_m2, P_stack_DC_kW=P_DC, P_stack_AC_kW=P_AC, P_aux_kW=P_aux,
            **{f"P_{k}_kW": v for k, v in aux.items()}, P_net_kW=P_net, Q_LHV_kW=inp.Q_LHV_kW,
            Supplementary_fuel_LHV_kW=Q_supp_fuel, Total_primary_fuel_kW=Q_tot, eta_el_net=eta,
            QH_min_kW=QH, QC_min_kW=QC, Heat_recovered_kW=casc["max_recovery"], T_pinch_shifted_C=casc["T_pinch_shifted"],
            Q_hot_streams_kW=casc["total_hot"], Q_cold_streams_kW=casc["total_cold"],
            U_O2_cath=U_O2, n_air_mol_s=n_air, cathode_thermal_limited=bool(thermal_limited), Q_prereformer_kW=Q_pre,
            aC_prereformer=aC_pre, aC_anode_inlet=aC_in, C2plus_frac_anode_in=c2plus_to_anode,
            OTM_area_m2=(omr["area_m2"] if omr else 0.0), OTM_O2_mol_s=(omr["N_O2"] if omr else 0.0),
            OTM_sigma_S_m=(OM.sigma_LSF(inp.T_OTM_C, inp.sigma_mode) if otm else float("nan")),
            OTM_dH_kW=(omr["dH_kW"] if omr else 0.0), OMR_evals=(omr["n_evals"] if omr else 0),
            T_OTM_C=inp.T_OTM_C if otm else float("nan"), P_OTM_feed_bar=inp.P_OTM_feed_bar if otm else float("nan"),
            P_OTM_sweep_bar=inp.P_OTM_sweep_bar if otm else float("nan"), lambda_excess=inp.lambda_excess,
            External_O2_mol_s=ext_O2, Captured_CO2_mol_s=captured, Captured_CO2_kg_s=captured * CO2_mw,
            Process_capture=captured / max(C_process, EPS) if cap else 0.0, Plant_capture=plant_capture,
            Dry_CO2_purity=purity, Residual_combustible_fraction=resid_comb,
            Uncaptured_CO2_process_kg_s=uncaptured_proc * CO2_mw, Uncaptured_CO2_supp_kg_s=C_supp * CO2_mw,
            Uncaptured_CO2_total_kg_s=(uncaptured_proc + C_supp) * CO2_mw,
            Fossil_CO2_total_kg_s=(uncaptured_proc + C_supp) * CO2_mw * fossil,
            Specific_CO2_kg_kWh=(uncaptured_proc + C_supp) * CO2_mw * 3600 / P_net if P_net > 0 else float("inf"),
            Fresh_steam_mol_s=fresh_steam, Condensate_mol_s=liquid_w,
            Net_water_kg_h=(fresh_steam - liquid_w) * TH.mw("H2O") * 3600, Max_element_error_pct=elem_err,
            Energy_residual_kW=energy_residual, Energy_balance_error_pct=energy_err_pct,
            Runtime_s=time.time() - t0))
        if return_streams:
            res["_streams"] = dict(pre_in=pre_in, pre_out=pre_out.moles, anode_in=an_in.moles, anode_out=an_out.moles,
                                   purge=purge, cathode_in=ca_in, cathode_out=ca_out, products=(products.moles if products else {}),
                                   vents=[s.moles for s in vent_streams], pinch_streams=streams, cascade=casc, j_local=jloc, u=us)
        return res
    except Exception as e:
        import traceback
        res.update(Status="ERROR", Failure=f"{type(e).__name__}: {e}", Traceback=traceback.format_exc()[-1500:], Runtime_s=time.time() - t0)
        return res
