"""Prepare the existing AWS reporting layout; NQCH runs its checkout directly."""
import json
import pathlib
import sys
import tomllib

root = pathlib.Path(sys.argv[1]).resolve()
revision = sys.argv[2]
reporting = True
name = "CQT-reporting"
source = root / "sources" / f"{name}-{revision}"
target = root / "apps" / name
changed = False
index = root / "state" / f"{name}-managed-files.json"
managed = []

def generated(relative):
    return (relative.parts[0] in {"data", "build", "logs", "reports"}
            or (reporting and str(relative) in {"report.pdf", "report.tex"}))

for src in source.rglob("*"):
    relative = src.relative_to(source)
    if generated(relative) or any(p in {".git", "__pycache__", ".venv", ".DS_Store"} for p in relative.parts):
        continue
    if src.is_symlink() and not src.resolve().is_relative_to(source.resolve()):
        raise RuntimeError(f"Source link escapes checkout: {relative}")
    dst = target / relative
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        continue
    managed.append(str(relative))
    # Resolve tracked internal symlinks, but never copy a link outside the source.
    resolved = src.resolve()
    if not resolved.is_relative_to(source.resolve()):
        raise RuntimeError(f"Source link escapes checkout: {relative}")
    if not resolved.exists():
        # The original repo contains unused broken aliases; retain them as links.
        if src.is_symlink() and not dst.exists() and not dst.is_symlink():
            dst.symlink_to(src.readlink())
            changed = True
        continue
    data = src.read_bytes()
    if dst.is_symlink():
        raise RuntimeError(f"Refusing to overwrite runtime symlink: {dst}")
    if not dst.exists() or dst.read_bytes() != data:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        dst.chmod(src.stat().st_mode & 0o777)
        changed = True
# Remove only obsolete files previously copied by this helper, retaining all
# generated data, reports and logs. A revision update must not leave old code.
for relative in json.loads(index.read_text()) if index.exists() else []:
    if relative not in managed and not generated(pathlib.Path(relative)):
        old = target / relative
        if not old.parent.resolve().is_relative_to(target.resolve()):
            raise RuntimeError("Invalid managed-file index")
        if old.is_file() or old.is_symlink():
            old.unlink()
            changed = True
new_index = json.dumps(sorted(managed)) + "\n"
if not index.exists() or index.read_text() != new_index:
    index.write_text(new_index)
    changed = True
dependencies = tomllib.loads((source / "pyproject.toml").read_text())["project"]["dependencies"]
req = target / "deployment-requirements.txt"
data = "\n".join(dependencies) + "\n"
if not req.exists() or req.read_text() != data:
    req.write_text(data)
    changed = True
if reporting:
    (target / "reports").mkdir(exist_ok=True)
    (target / "logs").mkdir(exist_ok=True)
print("changed" if changed else "unchanged")
