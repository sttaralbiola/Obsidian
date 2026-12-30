# Obsidian

A browser-based static Lua/Luau deobfuscation workspace.

## Supported engine families

- MoonSec V2
- MoonSec V3
- Legacy Federal V3 wrappers

Obsidian analyzes source text statically. Uploaded scripts are never executed. The backend applies request-size limits and returns decompiled text or a bounded error message.

## Deployment

This project uses Vercel's Python Functions runtime with FastAPI. The app is served from `public/`; the API endpoint is `POST /api/deobfuscate`.

## Engine attribution

The deobfuscation engine is based on **MoonSec Static Deobfuscator** by Melodieshusband, licensed under Apache License 2.0. See [LICENSE](LICENSE). The engine source is retained with its license; the Obsidian interface and API wrapper are separate project code.

## Limitations

Deobfuscation depends on the obfuscator format and sample. The supported engine families are not a guarantee that every version, customized build, or modified wrapper can be recovered. Review output before relying on it.
