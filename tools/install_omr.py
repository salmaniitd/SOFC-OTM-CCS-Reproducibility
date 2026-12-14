"""Retrieve the pinned, byte-verified upstream OMR source without editing it."""
from pathlib import Path
from urllib.request import urlopen, Request
import hashlib
import sys
ROOT = Path(__file__).resolve().parents[1]
COMMIT = "bfab7f264b9a768532c30353ec63c30a7eba85ed"
EXPECTED = "2aa3b4494a1451eda8e373ab465ca360dc05a6fd2a278501bd4520ba2d0aee65"
URL = f"https://raw.githubusercontent.com/KabitGit/Ideal-Equilibrium-Oxygen-Membrane-Reactor/{COMMIT}/OMR_model.py"

def main():
    target = ROOT / "OMR_model.py"
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() != EXPECTED:
            raise SystemExit("Existing OMR_model.py differs from the frozen version; not overwritten.")
        print("OMR_model.py: exact hash already present")
        return
    if len(sys.argv) == 2:
        content = Path(sys.argv[1]).read_bytes()
    elif len(sys.argv) == 1:
        with urlopen(Request(URL, headers={"User-Agent": "SOFC-reproducibility"}), timeout=45) as response:
            content = response.read(1000000)
    else:
        raise SystemExit("Usage: python tools/install_omr.py [path-to-existing-OMR_model.py]")
    if hashlib.sha256(content).hexdigest() != EXPECTED:
        raise SystemExit("OMR source hash mismatch; nothing written.")
    with target.open("xb") as f:
        f.write(content)
    print("OMR_model.py: verified exact frozen source", EXPECTED)

if __name__ == "__main__":
    main()
