from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN_DIR = ROOT / "luraph_engine" / "bin"


def run(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    print("[build] " + " ".join(command), flush=True)
    return subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        text=True,
        capture_output=capture,
    )


def ensure_build_tools() -> None:
    required = {
        "git": "git",
        "cmake": "cmake",
        "ninja": "ninja-build",
        "g++": "gcc-c++",
    }
    missing = [package for executable, package in required.items() if shutil.which(executable) is None]

    def has_static_library(compiler: str, library: str) -> bool:
        if not shutil.which(compiler):
            return False
        result = subprocess.run(
            [compiler, f"-print-file-name={library}"],
            text=True,
            capture_output=True,
            check=False,
        )
        path = result.stdout.strip()
        return result.returncode == 0 and path != library and Path(path).is_file()

    static_packages = []
    if not has_static_library("gcc", "libc.a") or not has_static_library("gcc", "libm.a"):
        static_packages.append("glibc-static")
    if not has_static_library("g++", "libstdc++.a"):
        static_packages.append("libstdc++-static")

    packages = list(dict.fromkeys([*missing, *static_packages]))
    if packages:
        dnf = shutil.which("dnf")
        if not dnf:
            raise RuntimeError(
                "The Vercel build image is missing native build packages: "
                + ", ".join(packages)
                + ". Install them in the build image before compiling Luau."
            )
        run([dnf, "install", "-y", *packages])

    still_missing = [name for name in required if shutil.which(name) is None]
    if still_missing:
        raise RuntimeError("Build tools remain unavailable after installation: " + ", ".join(still_missing))

    if not has_static_library("gcc", "libc.a") or not has_static_library("gcc", "libm.a"):
        raise RuntimeError("The C static runtime libraries are still missing after package installation.")
    if not has_static_library("g++", "libstdc++.a"):
        raise RuntimeError("The C++ static runtime library is still missing after package installation.")


def verify_runtime() -> None:
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    luau = BIN_DIR / "luau"
    ast = BIN_DIR / "luau-ast"

    for executable in (luau, ast):
        if not executable.is_file():
            raise RuntimeError(f"Luau build did not produce {executable.name}.")
        if not os.access(executable, os.X_OK):
            raise RuntimeError(f"Luau build did not preserve executable permissions for {executable.name}.")

        ldd = subprocess.run(["ldd", str(executable)], text=True, capture_output=True, check=False)
        if "not a dynamic executable" not in (ldd.stdout + ldd.stderr):
            raise RuntimeError(f"{executable.name} is not statically linked; refusing to deploy it.")

    with tempfile.TemporaryDirectory(prefix="obsidian-luau-smoke-") as temp_dir:
        source = Path(temp_dir) / "smoke.luau"
        source.write_text('print("OBSIDIAN_LUAU_OK")\n', encoding="utf-8")

        result = subprocess.run(
            [str(luau), str(source)],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if result.returncode != 0 or "OBSIDIAN_LUAU_OK" not in result.stdout:
            raise RuntimeError(
                "The Luau runtime smoke test failed: "
                + (result.stderr or result.stdout)[-500:]
            )

        parsed = subprocess.run(
            [str(ast), str(source)],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if parsed.returncode != 0:
            raise RuntimeError("luau-ast failed its smoke test: " + parsed.stderr[-500:])
        try:
            payload = json.loads(parsed.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("luau-ast did not return valid JSON.") from exc
        if "root" not in payload:
            raise RuntimeError("luau-ast output is missing its AST root.")

    print("[build] Both static Luau executables passed smoke tests.", flush=True)


def verify_python_helpers() -> None:
    core_dir = ROOT / "luraph_engine" / "core"
    sys.path.insert(0, str(core_dir))

    import tidy
    import fold
    from obfuscators.luraph_v14 import vmmap as v14_vmmap

    # Keep the V14 mapper contract aligned with the shared V15 lifter.
    factory = {
        "type": "AstExprFunction",
        "args": [],
        "body": {"type": "AstStatBlock", "body": []},
    }
    mapper_sample = {
        "type": "AstStatBlock",
        "body": [{
            "type": "AstStatAssign",
            "vars": [{
                "type": "AstExprIndexExpr",
                "expr": {"type": "AstExprLocal", "local": {"name": "factory_table"}},
                "index": {"type": "AstExprConstantNumber", "value": 60.0},
            }],
            "values": [factory],
        }],
    }
    assignments = v14_vmmap.ctor_assignments(mapper_sample)
    if (b"factory_table", 60) not in assignments:
        raise RuntimeError("The V14 mapper failed its constructor-assignment smoke test.")

    outer_param = {"name": "state", "location": "0,0"}
    outer_local = {"name": "cache", "location": "1,0"}
    nested_factory = {
        "type": "AstExprFunction",
        "args": [],
        "body": {"type": "AstStatBlock", "body": []},
    }
    outer_function = {
        "type": "AstExprFunction",
        "args": [outer_param],
        "body": {"type": "AstStatBlock", "body": [{
            "type": "AstStatLocal",
            "vars": [outer_local],
            "values": [nested_factory],
        }]},
    }
    enclosing = v14_vmmap.outer_decls(outer_function, nested_factory)
    if set(enclosing) != {"0,0", "1,0"}:
        raise RuntimeError("The V14 mapper failed its enclosing-declarations smoke test.")

    sample = (
        "--@marker\n"
        "-- URLs requested:\n"
        "--   https://example.invalid\n"
        "--\n"
        "-- [envlog] sample\n"
        "local value = 1\n"
    )
    cleaned = tidy.tidy(sample, preamble=False, fold_code=True)
    if "marker" in cleaned or "URLs requested" in cleaned or "local value = 1" not in cleaned:
        raise RuntimeError("The local tidy helper failed its smoke test.")

    folded = fold.strip_markers("--@marker\nreturn 1\n")
    if "marker" in folded or "return 1" not in folded:
        raise RuntimeError("The local fold helper failed its smoke test.")

    # Keep the bundled Prometheus engine importable and its cleanup pipeline
    # operational before the Vercel function is packaged.
    from unprom import Pipeline

    prom_sample = "return (function(...) local answer = (40 + 2) - (0 + 0); return answer end)(...)"
    prom_output, prom_context = Pipeline(options={"rename": "none", "devirt": "lift"}).run(prom_sample)
    if "42" not in prom_output or "40 + 2" in prom_output:
        raise RuntimeError("The Prometheus pipeline failed its arithmetic/wrapper smoke test.")
    failures = [note for note in prom_context.notes if "failed:" in note.lower()]
    if failures:
        raise RuntimeError("The Prometheus pipeline reported pass failures: " + " | ".join(failures[:3]))

    print("[build] Python trace helpers and Prometheus engine passed smoke tests.", flush=True)


def main() -> None:
    verify_python_helpers()
    ensure_build_tools()
    builder = ROOT / "luraph_engine" / "build_luau.py"
    run([sys.executable, str(builder), "--portable", "--jobs", "2"])
    verify_runtime()


if __name__ == "__main__":
    main()
