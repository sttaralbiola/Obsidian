import asyncio
import logging
import os
import shutil
import subprocess
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from moonsec import deobfuscate, detect_version
from moonsec.v3 import is_federal_v3

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("obsidian")

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
MAX_SOURCE_CHARS = 800_000
MAX_OUTPUT_CHARS = 2_500_000

ENGINE_CATALOG = [
    {"id": "auto", "label": "Auto detect", "status": "available"},
    {"id": "v2", "label": "MoonSec V2", "status": "available"},
    {"id": "v3", "label": "MoonSec V3 / Federal V3", "status": "available"},
    {"id": "luraph-v14-7", "label": "Luraph V14.7", "status": "unavailable"},
    {"id": "luraph-v14-8", "label": "Luraph V14.8", "status": "unavailable"},
    {"id": "luraph-v14-9", "label": "Luraph V14.9", "status": "unavailable"},
    {"id": "luraph-v15", "label": "Luraph V15 / V15.1", "status": "unavailable"},
    {"id": "prometheus", "label": "Prometheus", "status": "unavailable"},
    {"id": "ironbrew2", "label": "IronBrew 2", "status": "unavailable"},
]

UNAVAILABLE_ENGINES = {
    "luraph-v14-7": (
        "Luraph V14.7 is listed in the engine catalog but is not installed in this Vercel build. "
        "Its available implementation depends on a Node.js and Python tracing stack with native Luau tooling."
    ),
    "luraph-v14-8": (
        "Luraph V14.8 is listed in the engine catalog but is not installed in this Vercel build. "
        "Its available implementation depends on a Node.js and Python tracing stack with native Luau tooling."
    ),
    "luraph-v14-9": (
        "Luraph V14.9 is listed in the engine catalog but is not installed in this Vercel build. "
        "Its available implementation depends on a Node.js and Python tracing stack with native Luau tooling."
    ),
    "luraph-v15": (
        "Luraph V15 / V15.1 is listed in the engine catalog but is not installed in this Vercel build. "
        "Its implementation needs Node.js, Python, Linux Luau binaries and a longer-running tracing pipeline."
    ),
    "prometheus": (
        "Prometheus is listed in the engine catalog but is not installed in this Vercel build. "
        "The available research pipeline requires a Lua 5.1/LuaJIT runtime and has optional dynamic tracing; "
        "that tracing is not enabled on this multi-user endpoint."
    ),
    "ironbrew2": (
        "IronBrew 2 is listed in the engine catalog but is not installed in this Vercel build. "
        "The available implementation is a .NET/C# application and has not been ported to this runtime."
    ),
}

app = FastAPI(
    title="Obsidian",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


@app.get("/api/runtime-check")
async def runtime_check():
    checks = {}
    for name in ("node", "nodejs", "python3", "python", "dotnet", "lua", "luajit"):
        path = shutil.which(name)
        checks[name] = path
    for name in ("node", "python3", "dotnet", "lua"):
        exe = checks.get(name)
        if exe:
            try:
                p = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=3)
                checks[name + "_version"] = (p.stdout or p.stderr).strip()[:160]
            except Exception as exc:
                checks[name + "_version"] = type(exc).__name__
    checks["public_dir_exists"] = PUBLIC_DIR.is_dir()
    checks["platform"] = os.uname().sysname
    return checks


@app.get("/api/health")
async def health():
    return {"ok": True, "service": "Obsidian", "engine": "MoonSec V2 / V3"}


@app.get("/api/engines")
async def engines():
    return {
        "engines": ENGINE_CATALOG,
        "activeCount": sum(1 for item in ENGINE_CATALOG if item["status"] == "available"),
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
            if int(content_length) > 1_200_000:
                return JSONResponse(
                    status_code=413,
                    content={"error": "Request too large", "details": "Maximum upload size is 800,000 characters."},
                )
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "Invalid content length"})

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid request", "details": "Send JSON with a code field."})

    if not isinstance(payload, dict):
        return JSONResponse(status_code=400, content={"error": "Invalid request body"})

    source = payload.get("code")
    version = payload.get("version", "auto")

    if not isinstance(source, str) or not source.strip():
        return JSONResponse(status_code=400, content={"error": "No source provided", "details": "Paste or upload a Lua/Luau file first."})

    if len(source) > MAX_SOURCE_CHARS:
        return JSONResponse(status_code=413, content={"error": "Source is too large", "details": "Maximum source length is 800,000 characters."})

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

    if version not in ("auto", "v2", "v3"):
        return JSONResponse(status_code=400, content={"error": "Unsupported engine selection"})

    if source.count("\x00") > 8:
        return JSONResponse(status_code=400, content={"error": "Invalid source", "details": "The input contains too many null bytes."})

    unsupported_family = detect_unavailable_family(source)
    if version == "auto" and unsupported_family:
        return JSONResponse(
            status_code=422,
            content={
                "error": f"{unsupported_family} detected but not deployed",
                "details": (
                    f"Obsidian recognized a possible {unsupported_family} wrapper, but that engine is not active "
                    "on this Vercel deployment. Select a currently available MoonSec engine only for MoonSec-protected input."
                ),
            },
        )

    detected = detect_version(source)
    if is_federal_v3(source):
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

    try:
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
        "detectedEngine": detected_label,
        "selectedVersion": version,
        "inputCharacters": len(source),
        "outputCharacters": len(output),
        "outputLines": output.count("\n") + 1,
    }


# Vercel promotes the public/ directory to its static CDN and omits it from
# the Python function bundle. Mount it only for local development, where it
# remains on disk.
if PUBLIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="public")
