"""Explicitly run frozen model, with preflight checks and timestamped output."""
import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["SMOKE","PILOT","FULL"], default="SMOKE")
    args=p.parse_args()
    for check in ("check_archive.py","check_environment.py"):
        subprocess.run([sys.executable,str(ROOT/"tools"/check)],cwd=ROOT,check=True)
    out=ROOT/"local_runs"/(args.mode+"_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    command=[sys.executable,str(ROOT/"SOFC_OTM_CCS_0D_OPEN_SOURCE_V1_0_8.py"),"--mode",args.mode,"--excel",str(ROOT/"SOFC_External_Data_Robust_V8_0D_READY.xlsx"),"--output-dir",str(out)]
    print("Run output:",out,flush=True)
    subprocess.run(command,cwd=ROOT,check=True)

if __name__=="__main__":
    main()
