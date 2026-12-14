"""Verify frozen sources and archived numerical results using the Python standard library."""
import csv
import hashlib
import math
from pathlib import Path
from collections import Counter
ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "results/original/tables"

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def rows(name):
    with (TABLES / (name + ".csv")).open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def near(a,b,rel=1e-8,abs_=1e-9):
    return math.isclose(float(a),float(b),rel_tol=rel,abs_tol=abs_)

def main():
    n = 0
    for line in (ROOT / "SHA256SUMS.txt").read_text().splitlines():
        digest, name = line.split("  ", 1)
        p = ROOT / name
        require(p.is_file(), "Missing: " + name)
        require(hashlib.sha256(p.read_bytes()).hexdigest() == digest, "Hash mismatch: " + name)
        n += 1
    print(f"Archive integrity: {n} files verified")
    baseline = rows("Baseline_C0_C4")
    require(len(baseline)==18 and all(r["Status"]=="PASS" for r in baseline),"Baseline count/status differs")
    for r in baseline:
        if r["Configuration"]=="C0":
            require(near(r["CO2_capture_rate"],0),"C0 capture differs")
    sweep = rows("Design_Sweep_C2")
    counts = Counter(r["Fuel"] for r in sweep)
    passed = Counter(r["Fuel"] for r in sweep if r["Status"]=="PASS")
    require(counts=={"Methane":300,"Biogas":300,"Propane":300},"Screening count differs")
    require(passed=={"Methane":201,"Biogas":261,"Propane":199},"Feasible count differs")
    print("Screening:",dict(counts),"feasible:",dict(passed))
    pareto = rows("NSGAII_Pareto"); knees = rows("NSGAII_Knee")
    require(Counter(r["Fuel"] for r in pareto)=={"Methane":21,"Biogas":20,"Propane":26},"Pareto counts differ")
    require(Counter(r["Fuel"] for r in knees)=={"Methane":1,"Biogas":1,"Propane":1},"Knee counts differ")
    for r in pareto + knees:
        e4=float(r["C4_Annual_energy_kWh_y"]);e0=float(r["C0_Annual_energy_kWh_y"])
        i4=float(r["C4_Annual_emissions_tCO2_y"])/e4;i0=float(r["C0_Annual_emissions_tCO2_y"])/e0
        require(i0>i4,"Non-positive avoided intensity")
        cca=(float(r["C4_LCOE_USD_kWh"])-float(r["C0_LCOE_USD_kWh"]))/(i0-i4)
        require(near(cca,r["CO2_avoidance_cost_USD_t"]),"CCA mismatch: "+r["Fuel"])
        require(near(float(r["P_net_kW"])/float(r["Total_primary_fuel_input_kW"]),r["eta_el_net"]),"Efficiency mismatch")
    print("Pareto points: 67; knees: 3; CCA and efficiency reconstruction: PASS")
    for r in knees:
        print(r["Fuel"],f"eta={100*float(r['eta_el_net']):.2f}%",f"CCA={float(r['CO2_avoidance_cost_USD_t']):.2f} USD/tCO2")
    require(len(rows("Morris"))==30,"Morris count differs")
    require(len(rows("Common_Active_Area"))==18,"Common active-area count differs")
    for r in rows("Validation_Summary"):
        print("Recorded gate:",r["Gate"],r["Pass"],r["Metric"])
    print("PASS: archived results and integrity; no claim of independent physical validation.")

if __name__ == "__main__":
    main()
