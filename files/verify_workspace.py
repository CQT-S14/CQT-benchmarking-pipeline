"""Check editable sources and Keysight fallback without loading hardware drivers."""
import importlib.metadata as metadata
import importlib.util
import json
from pathlib import Path
import sys
import tomllib
from urllib.parse import unquote, urlparse

root = Path(sys.argv[1]).resolve()
expected = {"cqt-experiment": "CQT-experiments", "qibocal": "CQT-qibocal", "qibolab": "CQT-qibolab"}
for package, folder in expected.items():
    distribution = metadata.distribution(package)
    direct = json.loads(distribution.read_text("direct_url.json") or "{}")
    assert direct.get("dir_info", {}).get("editable"), f"{package} is not editable"
    actual = Path(unquote(urlparse(direct["url"]).path)).resolve()
    assert actual == root / folder, f"{package} editable source is {actual}"
    print(f"{package} {distribution.version}: editable at {actual}")
for package, folder in [("qibocal", "CQT-qibocal"), ("qibolab", "CQT-qibolab")]:
    spec = importlib.util.find_spec(package)
    assert spec is not None, f"Cannot resolve {package}"
    locations = [spec.origin] if spec.origin else list(spec.submodule_search_locations or [])
    assert locations and all(Path(p).resolve().is_relative_to(root / folder) for p in locations), (package, locations)
venv_site = root / "envs/runtime/lib/python3.12/site-packages"
fallback = root / "envs/keysight/lib/python3.12/site-packages"
assert (venv_site / "zzz_hardware_fallback.pth").read_text().strip() == str(fallback)
assert str(fallback) in sys.path, "Keysight fallback missing"
assert sys.path.index(str(venv_site)) < sys.path.index(str(fallback)), "Fallback shadows primary environment"
matrix = tomllib.loads((root / "CQT-experiments/workspace/compatibility_matrix.toml").read_text())
combo = max(matrix["combos"], key=lambda entry: entry["date"])
for package, version in combo.items():
    if package not in {"date", "description", "qibocal", "qibolab"}:
        assert metadata.version(package) == version, f"{package} differs from the workspace matrix"
print("Editable imports resolve to the three checkouts; Keysight fallback follows the primary environment.")
