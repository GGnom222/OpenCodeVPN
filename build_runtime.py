"""Build the self-contained router runtime archive bundled into the installer."""

from __future__ import annotations

import argparse
import json
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NODE_DIR_NAME = "node-v22.14.0-win-x64"
ROUTER_DIR_NAME = "OpenCode-Router"
ROUTER_PACKAGES = ("express", "cors", "better-sqlite3", "tsx")
BUILD_ONLY_PACKAGES = ("prebuild-install", "node-addon-api")
ROUTER_FILES = (
    "package.json",
    "tsconfig.json",
    "LICENSE",
    "bin/xray.exe",
    "bin/geoip.dat",
    "bin/geosite.dat",
    "bin/LICENSE",
)
NODE_FILES = ("node.exe", "LICENSE")


def default_runtime_base() -> Path:
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    return local / "Temp" / "opencode"


def resolve_package(router_dir: Path, parent: str, name: str) -> str | None:
    prefix = parent
    while True:
        candidate = (prefix + "/" if prefix else "") + "node_modules/" + name
        if (router_dir / candidate / "package.json").is_file():
            return candidate
        if not prefix:
            return None
        marker = prefix.rfind("/node_modules/")
        prefix = prefix[:marker] if marker != -1 else ""


def runtime_packages(router_dir: Path) -> list[str]:
    selected: set[str] = set()
    pending = [(f"node_modules/{name}", False) for name in ROUTER_PACKAGES]
    while pending:
        path, optional = pending.pop()
        if path in selected:
            continue
        pkg_file = router_dir / path / "package.json"
        if not pkg_file.is_file():
            if not optional:
                raise SystemExit(f"Missing dependency directory: {path}")
            continue
        meta = json.loads(pkg_file.read_text(encoding="utf-8"))
        selected.add(path)
        for name in meta.get("dependencies") or {}:
            if name in BUILD_ONLY_PACKAGES:
                continue
            resolved = resolve_package(router_dir, path, name)
            if resolved:
                pending.append((resolved, False))
            else:
                raise SystemExit(f"Missing dependency {name} for {path}")
        for name in meta.get("optionalDependencies") or {}:
            resolved = resolve_package(router_dir, path, name)
            if resolved:
                pending.append((resolved, True))
    return sorted(selected)


def add_file(bundle: zipfile.ZipFile, source: Path, arcname: str) -> int:
    if not source.is_file():
        raise SystemExit(f"Missing required file: {source}")
    bundle.write(source, arcname, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return 1


def add_tree(bundle: zipfile.ZipFile, source: Path, arc_root: str) -> int:
    count = 0
    for path in sorted(source.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            arcname = arc_root + "/" + path.relative_to(source).as_posix()
            count += add_file(bundle, path, arcname)
    return count


def build(node_dir: Path, router_dir: Path, output: Path) -> None:
    if not (node_dir / "node.exe").is_file():
        raise SystemExit(f"node.exe not found in --node-dir: {node_dir}")
    if not (router_dir / "bin" / "xray.exe").is_file():
        raise SystemExit(f"xray.exe not found in --router-dir: {router_dir}")
    packages = runtime_packages(router_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_output = output.with_suffix(output.suffix + ".tmp")
    count = 0
    with zipfile.ZipFile(temp_output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name in NODE_FILES:
            source = node_dir / name
            if source.is_file():
                count += add_file(bundle, source, f"{NODE_DIR_NAME}/{name}")
        count += add_file(bundle, router_dir / "bin" / "xray.exe", f"{ROUTER_DIR_NAME}/bin/xray.exe")
        for name in ROUTER_FILES:
            source = router_dir / name
            if name != "bin/xray.exe" and source.is_file():
                count += add_file(bundle, source, f"{ROUTER_DIR_NAME}/{name}")
        count += add_tree(bundle, router_dir / "src" / "backend", f"{ROUTER_DIR_NAME}/src/backend")
        for package in packages:
            count += add_tree(bundle, router_dir / package, f"{ROUTER_DIR_NAME}/{package}")
        # Router keeps its sqlite DB and active state inside its own data/ directory.
        bundle.writestr(f"{ROUTER_DIR_NAME}/data/.gitkeep", "")
        count += 1
    os.replace(temp_output, output)
    print(f"runtime archive: {output} ({output.stat().st_size} bytes, {count} files)")


def main() -> int:
    base = default_runtime_base()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node-dir", type=Path, default=base / NODE_DIR_NAME)
    parser.add_argument("--router-dir", type=Path, default=base / ROUTER_DIR_NAME)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "OpenCodeVPN-runtime.zip")
    args = parser.parse_args()
    build(args.node_dir, args.router_dir, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
