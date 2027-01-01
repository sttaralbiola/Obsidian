import asyncio
import logging
import json
import hmac
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from moonsec import deobfuscate, detect_version
from moonsec.v3 import is_federal_v3

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("obsidian")

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_SOURCE_BYTES * 2 + 65_536
MAX_SOURCE_CHARS = MAX_SOURCE_BYTES
MAX_OUTPUT_CHARS = 8_000_000
ACCESS_KEY = os.environ.get("ACCESS_KEY", "").strip()
LURAPH_ROOT = BASE_DIR / "luraph_engine"
LURAPH_CORE = LURAPH_ROOT / "core"
# Portable, statically linked Linux binaries are bundled in the function.
# This avoids runtime failures caused by a newer build-host glibc.
LURAPH_RUNTIME_BIN = LURAPH_ROOT / "bin"
LURAPH_BINARY_NAMES = ("luau", "luau-ast")

ENGINE_CATALOG = [
    {"id": "auto", "label": "Auto detect", "status": "available"},
    {"id": "v2", "label": "MoonSec V2", "status": "available"},
    {"id": "v3", "label": "MoonSec V3 / Federal V3", "status": "available"},
    {"id": "luraph-v14-7", "label": "Luraph V14.7", "status": "available"},
    {"id": "luraph-v14-8", "label": "Luraph V14.8 (experimental)", "status": "experimental"},
    {"id": "luraph-v14-9", "label": "Luraph V14.9 (experimental)", "status": "experimental"},
    {"id": "luraph-v15", "label": "Luraph V15 / V15.1", "status": "available"},
    {"id": "prometheus", "label": "Prometheus / unprom (experimental)", "status": "experimental"},
    {"id": "ironbrew2", "label": "IronBrew 2", "status": "unavailable"},
]

UNAVAILABLE_ENGINES = {
    "ironbrew2": (
        "IronBrew 2 is listed in the engine catalog but the Linux .NET runner has not been built for this deployment."
    ),
}



def ensure_luraph_binaries() -> dict:
    """Validate the bundled portable Linux Luau executables by running both."""
    if not LURAPH_RUNTIME_BIN.is_dir():
        raise RuntimeError(
            "Bundled Luau runtime is missing. The portable runtime build must complete before deployment."
        )

    resolved = {}
    for filename in LURAPH_BINARY_NAMES:
        executable = LURAPH_RUNTIME_BIN / filename
        if not executable.is_file():
            raise RuntimeError(
                f"Bundled Luau runtime file is missing: {filename}. Rebuild the portable runtime."
            )
        if not os.access(executable, os.X_OK):
            raise RuntimeError(
                f"Bundled Luau executable is missing its executable permission: {filename}."
            )
        resolved[filename] = str(executable)

    try:
        with tempfile.TemporaryDirectory(prefix="obsidian-luau-check-") as temp_dir:
            source_path = Path(temp_dir) / "smoke.luau"
            source_path.write_text('print("OBSIDIAN_LUAU_OK")\n', encoding="utf-8")

            runtime_result = subprocess.run(
                [resolved["luau"], str(source_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if runtime_result.returncode != 0 or "OBSIDIAN_LUAU_OK" not in runtime_result.stdout:
                detail = (runtime_result.stderr or runtime_result.stdout).strip()
                raise RuntimeError(
                    "Bundled Luau runtime failed its smoke test: "
                    + (detail[-500:] or f"exit code {runtime_result.returncode}")
                )

            ast_result = subprocess.run(
                [resolved["luau-ast"], str(source_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if ast_result.returncode != 0:
                detail = ast_result.stderr.strip() or f"exit code {ast_result.returncode}"
                raise RuntimeError("Bundled luau-ast failed its smoke test: " + detail[-500:])
            try:
                ast_payload = json.loads(ast_result.stdout)
            except json.JSONDecodeError as exc:
                raise RuntimeError("Bundled luau-ast returned invalid JSON.") from exc
            if "root" not in ast_payload:
                raise RuntimeError("Bundled luau-ast output is missing its AST root.")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Bundled Luau smoke test timed out: {exc.cmd[0]}") from exc
    except OSError as exc:
        raise RuntimeError(f"Bundled Luau executable is incompatible with this Vercel runtime: {exc}") from exc

    return resolved


def run_luraph_deobfuscation(source: str, version: str, game_id: str | None = None, place_id: str | None = None) -> dict:
    """Run the bundled Python Luraph pipeline with its offline Luau runtime."""
    if not LURAPH_CORE.is_dir() or not (LURAPH_ROOT / "runtime" / "envlog.luau").is_file():
        raise RuntimeError("Luraph engine source files are missing from this deployment.")

    ensure_luraph_binaries()
    core_path = str(LURAPH_CORE)
    if core_path not in sys.path:
        sys.path.insert(0, core_path)

    import harness as luraph_harness
    from obfuscators.base import Job
    from obfuscators.luraph_v15 import driver as luraph_driver
    from obfuscators.luraph_v15 import restore_header_newline

    luraph_harness.BIN = str(LURAPH_RUNTIME_BIN)
    os.environ.setdefault("DEVIRT_ROUND_BUDGET", "210")
    os.environ.setdefault("DEVIRT_BLOCK_STALL", "3")

    engine_version = "v14" if version.startswith("luraph-v14-") else "v15"
    if engine_version == "v14":
        # The V14 interpreter can spend additional time resolving nested
        # helper/closure state. Keep this below the serverless hard limit so
        # output finalization still has room to run.
        os.environ.setdefault("DEOB_V14_DECODE_BUDGET", "240")

    workdir = Path(tempfile.mkdtemp(prefix="obsidian-luraph-"))
    input_path = workdir / "input.lua"
    trace_path = workdir / "input.deobf.luau"
    source_latin1 = source.encode("utf-8").decode("latin-1")
    source_latin1 = restore_header_newline(source_latin1)
    input_path.write_text(source_latin1, encoding="latin-1")

    args = SimpleNamespace(
        no_devirt=False,
        no_hooks=False,
        max_runs=4,
        devirt_rounds=200,
        studio=False,
        studio_wait=0,
        port=0,
        budget=20,
        executor="Wave",
        strings=False,
        input_text=None,
        no_fold=False,
        raw=None,
        cfg=([f"__superz_game_id={game_id}"] if game_id else []) + ([f"__superz_place_id={place_id}"] if place_id else []),
        debug=False,
        timeout=60,
        keep_harness=False,
        no_tidy=False,
        keep_preamble=False,
    )
    job = Job(str(input_path), source_latin1, args, str(trace_path), False, "Luraph")
    job.source_path = str(input_path)

    try:
        result_path = luraph_driver.run(job, engine_version=engine_version)
        result_file = Path(result_path)
        if not result_file.is_file():
            raise RuntimeError("The Luraph engine finished without producing an output file.")
        output = result_file.read_text(encoding="utf-8", errors="replace")
        if not output.strip():
            raise RuntimeError("The Luraph engine returned empty output.")

        # The driver deliberately falls back to a cleaned runtime trace when
        # VM reconstruction fails. Keep it visible, but identify it correctly.
        trace_only = result_file.resolve() == trace_path.resolve()
        unresolved_constants = output.count("constant not decoded")
        runtime_stub_count = len(re.findall(r"(?im)^\s*local\s+function\s+luraph_runtime\d+\s*\(", output))
        if trace_only:
            output_mode = "partial_trace"
            warning = (
                "The VM could not be fully lifted. This is a cleaned runtime trace, "
                "not the complete reconstructed Lua source."
            )
        elif unresolved_constants or runtime_stub_count:
            output_mode = "partial_devirt"
            problems = []
            if unresolved_constants:
                problems.append(f"{unresolved_constants} unresolved constant placeholder(s)")
            if runtime_stub_count:
                problems.append(f"{runtime_stub_count} Luraph runtime function stub(s) that were not lifted")
            warning = "Incomplete VM reconstruction: " + "; ".join(problems) + ". The output is not the full original source."
        else:
            output_mode = "reconstructed"
            warning = None
        return {
            "output": output,
            "outputMode": output_mode,
            "warning": warning,
            "unresolvedConstants": unresolved_constants,
            "runtimeStubs": runtime_stub_count,
        }
    except SystemExit as exc:
        message = str(exc).strip() or "The Luraph engine could not process this input."
        raise RuntimeError(message[:700]) from exc
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def run_prometheus_deobfuscation(source: str) -> dict:
    """Run the pure-Python Prometheus pipeline; output is explicitly experimental."""
    from unprom import Pipeline

    pipeline = Pipeline(options={"rename": "auto", "devirt": "lift", "indent": "  "})
    output, context = pipeline.run(source)
    if not isinstance(output, str) or not output.strip():
        raise RuntimeError("Prometheus returned empty output.")
    notes = context.notes[:6]
    warning = (
        "Prometheus analysis is experimental. The engine supports selected Prometheus and "
        "WeAreDevs-style transformations; inspect the result for remaining VM or encrypted sections."
    )
    if notes:
        warning += " Some passes reported limitations: " + " | ".join(notes)
    return {"output": output, "outputMode": "experimental", "warning": warning}


def parse_optional_id(value, label: str):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label} must contain digits only.")
    value = str(value).strip()
    if not value.isdigit() or len(value) > 20 or int(value) <= 0:
        raise ValueError(f"{label} must be a positive numeric ID.")
    return value


def detect_luraph_version(source: str):
    header = re.search(
        r"Luraph Obfuscator v(14|15)(?:\.(\d+))?",
        source[:800],
        re.IGNORECASE,
    )
    if header:
        major = header.group(1)
        minor = header.group(2) or ""
        if major == "15":
            return "luraph-v15"
        if minor in ("7", "8", "9"):
            return f"luraph-v14-{minor}"
        return "luraph-v14-7"
    if "return setmetatable({" in source[:65_536] and (
        "lph_" in source[:200_000].lower() or "LPH" in source[:200_000]
    ):
        return "luraph-v15"
    return None

app = FastAPI(
    title="Obsidian",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    protected_api = request.url.path.startswith("/api/") and request.url.path != "/api/health"
    supplied_key = request.headers.get("x-access-key", "")
    if protected_api and ACCESS_KEY and not hmac.compare_digest(
        supplied_key.encode("utf-8"), ACCESS_KEY.encode("utf-8")
    ):
        response = JSONResponse(
            status_code=401,
            content={
                "error": "Access denied",
                "details": "Enter the project access key to use this endpoint.",
            },
        )
    else:
        response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/luraph/status")
async def luraph_status():
    try:
        bins = await asyncio.to_thread(ensure_luraph_binaries)
        return {"ok": True, "engine": "Luraph V14 / V15", "runtime": "Linux Luau", "binaries": list(bins)}
    except Exception as exc:
        logger.warning("Luraph runtime setup failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content={"ok": False, "error": "Luraph runtime unavailable", "details": str(exc)[:500]},
        )


@app.get("/api/health")
async def health():
    return {"ok": True, "service": "Obsidian", "engine": "MoonSec V2 / V3", "accessKeyRequired": bool(ACCESS_KEY)}


@app.get("/api/engines")
async def engines():
    return {
        "engines": ENGINE_CATALOG,
        "activeCount": sum(1 for item in ENGINE_CATALOG if item["status"] in ("available", "experimental")),
    }


def detect_unavailable_family(source: str):
    sample = source[:80_000].lower()
    if "luraph" in sample or "lph_encstr" in sample or "lph_crash" in sample:
        return "Luraph"
    if "ironbrew" in sample or "ironbrew2" in sample:
        return "IronBrew 2"
    if "prometheus" in sample and ("obfuscator" in sample or "vmify" in sample):
        return "Prometheus"
    return None


@app.post("/api/deobfuscate")
async def run_deobfuscation(request: Request):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_REQUEST_BYTES:
                return JSONResponse(status_code=413, content={"error": "Request too large", "details": "Maximum source file size is 2 MB."})
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "Invalid content length"})

    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_REQUEST_BYTES:
            return JSONResponse(status_code=413, content={"error": "Request too large", "details": "Maximum source file size is 2 MB."})
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid request", "details": "Send JSON with a code field."})

    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Invalid request body"})

    source = payload.get("code")
    version = payload.get("version", "auto")
    try:
        game_id = parse_optional_id(payload.get("gameId"), "Universe ID")
        place_id = parse_optional_id(payload.get("placeId"), "Place ID")
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": "Invalid game configuration", "details": str(exc)})

    if not isinstance(source, str) or not source.strip():
        return JSONResponse(status_code=400, content={"error": "No source provided", "details": "Paste or upload a Lua/Luau file first."})

    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        return JSONResponse(status_code=413, content={"error": "Source is too large", "details": "Maximum source file size is 2 MB."})

    if not isinstance(version, str):
        return JSONResponse(status_code=400, content={"error": "Invalid engine selection"})

    if version in UNAVAILABLE_ENGINES:
        return JSONResponse(
            status_code=501,
            content={
                "error": "Engine not deployed",
                "details": UNAVAILABLE_ENGINES[version],
            },
        )

    if version not in ("auto", "v2", "v3", "luraph-v14-7", "luraph-v14-8", "luraph-v14-9", "luraph-v15", "prometheus"):
        return JSONResponse(status_code=400, content={"error": "Unsupported engine selection"})

    if source.count("\x00") > 8:
        return JSONResponse(status_code=400, content={"error": "Invalid source", "details": "The input contains too many null bytes."})

    if version == "auto":
        detected_luraph = detect_luraph_version(source)
        if detected_luraph:
            version = detected_luraph
        else:
            unsupported_family = detect_unavailable_family(source)
            if unsupported_family == "Prometheus":
                version = "prometheus"
            elif unsupported_family:
                return JSONResponse(
                    status_code=422,
                    content={
                        "error": f"{unsupported_family} detected but not deployed",
                        "details": (
                            f"Obsidian recognized a possible {unsupported_family} wrapper, but that engine is not active "
                            "on this Vercel deployment."
                        ),
                    },
                )

    if (game_id or place_id) and version != "luraph-v15":
        return JSONResponse(status_code=400, content={"error": "Game IDs only apply to Luraph V15.1", "details": "Select Luraph V15 / V15.1 or Auto-detect a V15.1 script before using these optional fields."})

    detected = detect_version(source)
    if version == "prometheus":
        detected_label = "Prometheus / unprom (experimental)"
    elif version == "luraph-v14-7":
        detected_label = "Luraph V14.7"
    elif version == "luraph-v14-8":
        detected_label = "Luraph V14.8 (experimental)"
    elif version == "luraph-v14-9":
        detected_label = "Luraph V14.9 (experimental)"
    elif version == "luraph-v15":
        detected_label = "Luraph V15 / V15.1"
    elif is_federal_v3(source):
        detected_label = "Federal V3"
    elif version == "v2":
        detected_label = "MoonSec V2"
    elif version == "v3":
        detected_label = "MoonSec V3"
    elif detected == "v2":
        detected_label = "MoonSec V2"
    elif detected == "v3":
        detected_label = "MoonSec V3"
    else:
        detected_label = "Auto-detect"

    output_mode = "reconstructed"
    output_warning = None
    unresolved_constants = 0
    try:
        if version.startswith("luraph-"):
            result = await asyncio.to_thread(run_luraph_deobfuscation, source, version, game_id, place_id)
            if isinstance(result, dict):
                output = result.get("output", "")
                output_mode = result.get("outputMode", "reconstructed")
                output_warning = result.get("warning")
                unresolved_constants = int(result.get("unresolvedConstants", 0) or 0)
            else:
                output = result
        elif version == "prometheus":
            result = await asyncio.to_thread(run_prometheus_deobfuscation, source)
            output = result["output"]
            output_mode = result["outputMode"]
            output_warning = result["warning"]
        else:
            output = await asyncio.to_thread(deobfuscate, source, version)
        if not isinstance(output, str) or not output.strip():
            raise ValueError("The engine returned an empty result.")
        if len(output) > MAX_OUTPUT_CHARS:
            return JSONResponse(
                status_code=413,
                content={"error": "Output is too large", "details": "The reconstructed output exceeded the safety limit."},
            )
    except Exception as exc:
        logger.warning("Deobfuscation failed: %s", type(exc).__name__)
        message = str(exc).strip() or "The selected engine could not process this input."
        return JSONResponse(
            status_code=422,
            content={"error": "Deobfuscation failed", "details": message[:700]},
        )

    return {
        "ok": True,
        "output": output,
        "outputMode": output_mode,
        "warning": output_warning,
        "unresolvedConstants": unresolved_constants,
        "runtimeStubs": int(result.get("runtimeStubs", 0) or 0) if version.startswith("luraph-") and isinstance(result, dict) else 0,
        "detectedEngine": detected_label,
        "selectedVersion": version,
        "inputCharacters": len(source),
        "outputCharacters": len(output),
        "outputLines": output.count("\n") + 1,
    }


# Vercel serves public/ assets directly from its CDN. Only mount the
# directory when explicitly requested for local development.
if os.environ.get("OBSIDIAN_LOCAL_STATIC") == "1" and PUBLIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="public")
