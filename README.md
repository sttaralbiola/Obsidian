# Obsidian

A browser-based Lua/Luau deobfuscation workspace with a dark, mobile-friendly interface.

## Engines

**Active**
- MoonSec V2
- MoonSec V3
- Federal V3
- Luraph V14.7
- Luraph V15 / V15.1

**Experimental**
- Luraph V14.8
- Luraph V14.9
- Prometheus / unprom (selected Prometheus and WeAreDevs-style builds)

**Catalog only — not deployed**
- IronBrew 2

Prometheus uses the MIT-licensed, pure-Python `unprom` pipeline. It is experimental: the project documents partial handling for several transformations and known limitations in some VM/upvalue cases. It must not be treated as a universal Prometheus or Luau deobfuscator.

## Processing model

MoonSec requests use static parsing and transformation. Prometheus requests run through the vendored `unprom` Python pipeline. The Luraph engine uses its bundled offline Luau harness to inspect and simulate the protected program; it does not connect to a live Roblox client or executor. For certain game-locked Luraph V15.1 scripts, the optional Universe ID and Place ID fields configure the offline harness. This does not guarantee that every encrypted function can be lifted. A generated `luraph_runtimeN` stub means that function was not reconstructed; the API reports it as partial output rather than claiming success. Upload only scripts you own or have permission to analyze.

The Luraph Linux executables are fetched from a pinned upstream commit into the function's writable temporary directory. Their Git object hashes are checked before execution. The engine source and runtime data are bundled under `luraph_engine/`.

## Deployment

Vercel Python Functions + FastAPI serve the API and the static frontend in `public/`. The primary API endpoint is `POST /api/deobfuscate`. `GET /api/engines` lists engine availability.

## Attribution and licenses

- MoonSec parsing engine: based on **MoonSec Static Deobfuscator** by Melodieshusband. Its Apache License 2.0 is retained at [LICENSE](LICENSE).
- Luraph V14/V15 engine: based on **Luraph v15.1 Deobfuscator** by ServerDeadd, licensed under MIT. The upstream license is retained at [luraph_engine/LICENSE](luraph_engine/LICENSE).
- Prometheus engine: based on **unprom** by its contributors, licensed under MIT. The upstream license is retained at [unprom/LICENSE](unprom/LICENSE).

The Obsidian frontend and FastAPI wrapper are separate project code.

## Limits

Source uploads are limited to 2 MiB (2,097,152 bytes); output is bounded at 8,000,000 characters. Deobfuscation quality depends on the obfuscator build and script. Luraph runtime stubs and experimental Prometheus output are explicitly marked as incomplete or requiring review rather than being labelled complete.
