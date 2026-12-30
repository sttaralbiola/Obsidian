import asyncio
import logging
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


@app.get("/api/health")
async def health():
    return {"ok": True, "service": "Obsidian", "engine": "MoonSec V2 / V3"}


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

    if version not in ("auto", "v2", "v3"):
        return JSONResponse(status_code=400, content={"error": "Unsupported engine selection"})

    if source.count("\x00") > 8:
        return JSONResponse(status_code=400, content={"error": "Invalid source", "details": "The input contains too many null bytes."})

    detected = detect_version(source)
    if is_federal_v3(source):
        detected_label = "Federal V3"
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


app.mount("/", StaticFiles(directory=str(PUBLIC_DIR), html=True), name="public")
