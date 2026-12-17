"""Techno-economics for V1.1.0 (all unit costs from the V8 workbook sheets 09/30, same provenance labels as V1.0.8).

Changes vs V1.0.8 (Gate 2 decision 9):
  * heat-exchanger cost on the duty recovered by the heat cascade; condenser cost on the cold-utility duty
  * stack replacement (Stack_lifetime_h, Stack_replacement_fraction) and OTM membrane replacement
    (OTM_membrane_lifetime, Replacement_fraction_of_module_CAPEX, Housing_fraction) as present-value annuities
  * vacuum pump priced with Vacuum_CAPEX; decommissioning (Decommissioning_fraction) at end of life
  * fuel cost on the total primary fuel (process + supplementary burner)
  * optional O2 supply cost adder for C1 (USD/t O2; default 0 = electricity-only, as V1.0.8) for break-even analysis
CO2 avoidance cost: electricity-normalised (LCOE_cap - LCOE_ref)/(I_ref - I_cap), V1.0.8 definition.
"""
from __future__ import annotations
import math

EPS = 1e-20


def crf(r, n):
    return 1.0 / n if abs(r) < 1e-12 else r * (1 + r) ** n / ((1 + r) ** n - 1)


def pv_series(cost, every_years, life_years, r):
    """Present value of identical replacement costs at t = every, 2*every, ... < life."""
    if every_years <= 0 or cost <= 0:
        return 0.0
    pv, t = 0.0, every_years
    while t < life_years - 1e-9:
        pv += cost / (1 + r) ** t
        t += every_years
    return pv


def economics(data, r, over=None):
    o = dict(over or {})
    E = lambda k, d=0.0: float(o.get(k, data.econ_value(k, default=d)))
    OE = lambda k, d=0.0: float(o.get(k, data.otm_econ_value(k, default=d)))
    if r.get("Status") not in ("PASS", "INFEASIBLE") or not (r.get("P_net_kW", 0) > 0):
        return dict(LCOE_USD_kWh=float("inf"), CAPEX_USD=float("inf"), Annual_emissions_tCO2_y=float("inf"),
                    Annual_energy_kWh_y=0.0)
    rate = E("Discount_Rate", 0.08); life = E("Project_Life", 25); cf = E("Capacity_Factor", 0.85)
    hours = 8760.0 * cf
    P_stack = r["P_stack_DC_kW"]; P_net = r["P_net_kW"]
    stack_power = E("Stack_CAPEX", 1200) * P_stack
    stack_area = E("Active_Area_CAPEX_reference", 4000) * r["Active_area_m2"]
    stack = max(stack_power, stack_area)
    reformer = E("Reformer_CAPEX", 450) * r["Q_LHV_kW"]
    bop = E("BOP_CAPEX", 300) * P_stack
    inverter = E("DC_AC_inverter_CAPEX", 110) * P_stack
    hex_ = E("Heat_exchanger_CAPEX", 150) * max(0.0, r.get("Heat_recovered_kW", 0.0)) * float(o.get("hex_cost_factor", 1.0))
    cond = E("Condenser_CAPEX", 110) * max(0.0, r.get("QC_min_kW", 0.0))
    mem = OE("OTM_membrane_cost", 400) * r.get("OTM_area_m2", 0.0)
    housing = OE("Housing_fraction_of_membrane_cost", 0.10) * mem
    otm = (mem + housing) * OE("Installed_cost_multiplier", 1.34)
    comp_kW = sum(r.get(k, 0.0) for k in ("P_cathode_air_compressor_kW", "P_fuel_compressor_kW", "P_OTM_feed_compressor_kW",
                                          "P_CO2_recycle_compressor_kW", "P_CO2_compression_kW"))
    comp = OE("Compressor_CAPEX", 200) * comp_kW
    vac = OE("Vacuum_CAPEX", 260) * r.get("P_vacuum_pump_kW", 0.0)
    direct = stack + reformer + bop + inverter + hex_ + cond + otm + comp + vac
    capex = direct * (1 + E("Installation_EPC_fraction", 0.25) + E("Contingency_fraction", 0.10))
    ann_capex = capex * crf(rate, life)
    # replacements
    stack_life_y = E("Stack_lifetime_h", 40000) / hours
    pv_stack = pv_series(E("Stack_replacement_fraction", 0.6) * stack, stack_life_y, life, rate)
    pv_otm = pv_series(OE("Replacement_fraction_of_module_CAPEX", 0.8) * (mem + housing), OE("OTM_membrane_lifetime", 6), life, rate) if mem > 0 else 0.0
    pv_decom = E("Decommissioning_fraction", 0.03) * capex / (1 + rate) ** life
    ann_repl = (pv_stack + pv_otm + pv_decom) * crf(rate, life)
    E_y = P_net * hours
    fixed_om = E("Fixed_OM_pct_CAPEX_y", 3.5) / 100.0 * capex
    var_om = E("Variable_OM_USD_MWh", 5.0) * E_y / 1000.0
    price = float(o.get("fuel_price_USD_GJ", data.econ_value({"Methane": "Methane_Price", "Biogas": "Biogas_Price", "Propane": "Propane_Price"}[r["Fuel"]], default=10.0)))
    fuel = r["Total_primary_fuel_kW"] * hours * 0.0036 * price
    water = max(0.0, r.get("Net_water_kg_h", 0.0)) / 1000.0 * hours * E("Process_water_USD_m3", 0.8)
    cap_t = r.get("Captured_CO2_kg_s", 0.0) * 3.6 * hours
    ts = cap_t * E("CO2_transport_storage_cost", 15.0)
    o2 = r.get("External_O2_mol_s", 0.0) * 0.031998 * 3.6 * hours * float(o.get("O2_supply_cost_USD_t", 0.0))
    annual = ann_capex + ann_repl + fixed_om + var_om + fuel + water + ts + o2
    em = r.get("Uncaptured_CO2_total_kg_s", 0.0) * 3.6 * hours
    em_f = r.get("Fossil_CO2_total_kg_s", 0.0) * 3.6 * hours
    return dict(CAPEX_USD=capex, Direct_CAPEX_USD=direct, CAPEX_stack=stack, CAPEX_reformer=reformer, CAPEX_BOP=bop,
                CAPEX_inverter=inverter, CAPEX_HEX=hex_, CAPEX_condenser=cond, CAPEX_OTM=otm, CAPEX_compressors=comp,
                CAPEX_vacuum=vac, Annualized_CAPEX_USD_y=ann_capex, Annualized_replacement_USD_y=ann_repl,
                Fixed_OM_USD_y=fixed_om, Variable_OM_USD_y=var_om, Fuel_cost_USD_y=fuel, Water_cost_USD_y=water,
                CO2_TS_cost_USD_y=ts, O2_supply_cost_USD_y=o2, Annual_cost_USD_y=annual, Annual_energy_kWh_y=E_y,
                LCOE_USD_kWh=annual / max(E_y, EPS), Annual_emissions_tCO2_y=em, Annual_fossil_emissions_tCO2_y=em_f,
                Annual_captured_tCO2_y=cap_t)


def avoidance_cost(cap, ref, basis="gross"):
    k = "Annual_emissions_tCO2_y" if basis == "gross" else "Annual_fossil_emissions_tCO2_y"
    if cap.get("Annual_energy_kWh_y", 0) <= EPS or ref.get("Annual_energy_kWh_y", 0) <= EPS:
        return float("inf")
    Ic = cap[k] / cap["Annual_energy_kWh_y"]; Ir = ref[k] / ref["Annual_energy_kWh_y"]
    if Ir - Ic <= 1e-15:
        return float("inf")
    return (cap["LCOE_USD_kWh"] - ref["LCOE_USD_kWh"]) / (Ir - Ic)
