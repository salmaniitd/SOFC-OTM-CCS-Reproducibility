"""Check recorded dependency versions and exact OMR bytes; does not run physics."""
import hashlib
import importlib.metadata as md
import importlib.util
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def main():
    versions = json.loads((ROOT / "results/original/run_metadata.json").read_text())["versions"]
    errors = []
    print("Python:", sys.version.split()[0], "(recorded 3.10.21)")
    if sys.version_info[:2] != (3, 10):
        errors.append("Python major/minor differs from 3.10")
    elif sys.version_info[:3] != (3,10,21):
        print("NOTE: Python patch differs; exact environment parity is not established")
    for item in (ROOT / "environment/requirements-core.txt").read_text().splitlines():
        name, expected = item.split("==")
        try:
            found = md.version(name)
        except md.PackageNotFoundError:
            found = "MISSING"
        print(f"{name}: {found} (recorded {expected})")
        if found != expected:
            errors.append(f"{name}: {found} != {expected}")
    spec = importlib.util.find_spec("OMR_model")
    if spec is None or spec.origin is None:
        errors.append("OMR_model missing: run python tools/install_omr.py")
    else:
        digest = hashlib.sha256(Path(spec.origin).read_bytes()).hexdigest()
        print("OMR_model SHA-256:", digest)
        if digest != versions["OMR_model_sha256"]:
            errors.append("OMR_model hash mismatch")
    if errors:
        print("PRE-FLIGHT FAILED:\n" + "\n".join(errors))
        return 1
    print("PRE-FLIGHT PASSED (version checks only; not physical validation)")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
