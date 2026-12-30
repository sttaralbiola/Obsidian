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

**Catalog only — not deployed**
- Prometheus
- IronBrew 2

The selector and API expose only engines that are installed. Prometheus and IronBrew 2 remain disabled until their runtime and output formats have been validated for this deployment.

## Processing model

MoonSec requests use static parsing and transformation. The Luraph engine uses its bundled offline Luau harness to inspect and simulate the protected program; it does not connect to a live Roblox client or executor. Because the Luraph engine runs code in an offline analysis runtime, upload only scripts you own or have permission to analyze. Results can be incomplete, especially for experimental Luraph versions.

The Luraph Linux executables are fetched from a pinned upstream commit into the function's writable temporary directory. Their Git object hashes are checked before execution. The engine source and runtime data are bundled under `luraph_engine/`.

## Deployment

Vercel Python Functions + FastAPI serve the API and the static frontend in `public/`. The primary API endpoint is `POST /api/deobfuscate`. `GET /api/engines` lists engine availability.

## Attribution and licenses

- MoonSec parsing engine: based on **MoonSec Static Deobfuscator** by Melodieshusband. Its Apache License 2.0 is retained at [LICENSE](LICENSE).
- Luraph V14/V15 engine: based on **Luraph v15.1 Deobfuscator** by ServerDeadd, licensed under MIT. The upstream license is retained at [luraph_engine/LICENSE](luraph_engine/LICENSE).

The Obsidian frontend and FastAPI wrapper are separate project code.

## Limits

Uploads are limited to 800,000 characters and reconstructed output is bounded. Deobfuscation quality depends on the specific obfuscator build and script. Review the output rather than treating it as guaranteed original source.
