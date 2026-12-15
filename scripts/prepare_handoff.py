# -*- coding: utf-8 -*-
"""生成交接给队友的压缩包：不包含 .env、data、node_modules、dist 和缓存。"""
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "dist-handoff"
OUT = OUT_DIR / "软件创新大赛-交接版.zip"
EXCLUDE_DIRS = {
    "node_modules",
    "dist",
    "dist-handoff",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "data",
}
EXCLUDE_FILES = {".env", ".DS_Store"}


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in EXCLUDE_DIRS for part in rel.parts):
        return False
    if rel.name in EXCLUDE_FILES:
        return False
    if rel.suffix in {".pyc", ".pyo"}:
        return False
    return True


def main() -> int:
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and included(p))
    OUT_DIR.mkdir(exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    names = set(zipfile.ZipFile(OUT).namelist())
    forbidden = {".env"}
    leaked = forbidden & names
    if leaked:
        raise SystemExit(f"拒绝生成：压缩包里有敏感文件 {leaked}")
    if any(name.startswith("data/") for name in names):
        raise SystemExit("拒绝生成：压缩包里包含 data/")
    size_mb = OUT.stat().st_size / 1024 / 1024
    print(f"已生成 {OUT}（{len(files)} 个文件，{size_mb:.1f} MB）")
    print("已排除：.env、data/、node_modules/、dist/、.git、缓存")
    print("压缩包内包含 README.md、项目说明书、docs/交接说明书.md、.env.example")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
