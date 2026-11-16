"""Record actual versions and deployment time; never serialize environment variables."""
import datetime
import hashlib
import importlib.metadata
import json
import pathlib
import subprocess
import sys

root = pathlib.Path(sys.argv[1]).resolve()
def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()
sources = {}
for path in sorted((list((root / "sources").iterdir()) if (root / "sources").exists() else []) + [root / name for name in ("CQT-experiments", "CQT-qibocal", "CQT-qibolab")]):
    if (path / ".git").exists():
        sources[path.name] = git(path, "rev-parse", "HEAD")
platform = root / "platforms"
platform_files = {}
if platform.exists():
    for path in sorted(platform.rglob("*")):
        if path.is_file() and not any(p in {".git", "__pycache__"} for p in path.relative_to(platform).parts):
            platform_files[str(path.relative_to(platform))] = hashlib.sha256(path.read_bytes()).hexdigest()
recipe_dir = root / "CQT-experiments/workspace"
constraints = recipe_dir / "compatibility_matrix.toml" if sys.argv[2] == "experiments" else root / "requirements/constraints.txt"
data = {
    "component": sys.argv[2], "sources": sources,
    "python": sys.version, "python_executable": sys.executable,
    # Respect import-path precedence when a vendor fallback has duplicate packages.
    "packages": {name: importlib.metadata.version(name) for name in sorted(
        {d.metadata["Name"] for d in importlib.metadata.distributions()})},
    "platform_revision": git(platform, "rev-parse", "HEAD") if platform.exists() else None,
    "platform_file_sha256": platform_files,
    "runtime_config_sha256": hashlib.sha256((root / "config/runtime.json").read_bytes()).hexdigest(),
    "constraints_sha256": hashlib.sha256(constraints.read_bytes()).hexdigest(),
    "constraints_source": str(constraints.relative_to(root)),
    "workspace_recipe_sha256": {name: hashlib.sha256((recipe_dir / name).read_bytes()).hexdigest() for name in ("setup_dev_env.sh", "resolve_constraints.py", "compatibility_matrix.toml")} if sys.argv[2] == "experiments" else None,
}
path = root / "deployment-manifest.json"
previous = json.loads(path.read_text()) if path.exists() else {}
previous.pop("deployed_at_utc", None)
if previous != data:
    data["deployed_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    path.chmod(0o600)
    print("changed")
else:
    print("unchanged")
