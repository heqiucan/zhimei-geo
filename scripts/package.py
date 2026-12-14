"""Build clean zips (no __pycache__, node_modules, .env, sqlite, dist).  python scripts/package.py"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"__pycache__", "node_modules", ".venv", "dist", "tmp", ".git", ".pytest_cache"}
SKIP_SUFFIX = {".pyc", ".sqlite3", ".log"}
SKIP_NAMES = {".env"}

def build(name: str, folders: list[str], extra_files: list[str]) -> None:
    out = ROOT / f"{name}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        paths = [ROOT / f for f in extra_files if (ROOT / f).exists()]
        for folder in folders:
            paths += [p for p in (ROOT / folder).rglob("*") if p.is_file()]
        for p in paths:
            rel = p.relative_to(ROOT)
            if set(rel.parts) & SKIP_DIRS or p.suffix in SKIP_SUFFIX or p.name in SKIP_NAMES:
                continue
            z.write(p, rel.as_posix())
    print(f"{out.name}: {out.stat().st_size/1024:.0f} KB")

build("backend", ["backend"], [".env.example", ".gitignore"])
build("frontend", ["frontend"], [])
build("scripts_docs", ["scripts", "docs"], [])
