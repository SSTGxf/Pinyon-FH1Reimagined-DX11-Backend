"""Read-only inventory scan. Usage: python tools/scan_inventory.py [base]
Default base is the VM workspace; on PC pass a root containing the area
trees. Prints JSON to stdout; writes nothing, uploads nothing."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from div4.inventory import classify

if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else str(Path.home() / "workspace")
    print(json.dumps(classify(base), indent=2, sort_keys=True))
