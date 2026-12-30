"""Python implementation of the Luraph trace cleanup helpers.

This mirrors the project's src/tidy.js behavior. It is a local module used by
traceout.py; it is not the unrelated third-party 'tidy' package.
"""
from __future__ import annotations

import re

_MARKERS = re.compile(r"--@\\S*\\n?")


def strip_markers(text: str) -> str:
    """Remove internal instrumentation markers from trace output."""
    return _MARKERS.sub("", text)


def strip_preamble(text: str) -> str:
    """Remove the Luraph environment-probe prefix when it is present."""
    lines = text.split("\\n")
    cut = 0
    for index, line in enumerate(lines[:120]):
        if (
            "Path2D:GetTangentOnCurveArcLength" in line
            or "ScreenGui:Destroy()" in line
        ):
            cut = index + 1
    if cut:
        return "\\n".join(lines[cut:]).lstrip("\\n")
    return text


def strip_annotations(text: str) -> str:
    """Remove envlog annotations and the associated multi-line URL list."""
    clean: list[str] = []
    in_url_list = False

    for line in text.split("\\n"):
        trimmed = line.strip()

        if (
            trimmed.startswith("-- URLs requested:")
            or trimmed.startswith("-- remotes fired/invoked:")
            or trimmed.startswith("-- non-standard globals touched:")
            or trimmed.startswith("-- anti-tamper trap")
        ):
            in_url_list = True
            continue

        if in_url_list:
            if trimmed.startswith("--   ") or trimmed == "--":
                continue
            in_url_list = False

        if (
            trimmed.startswith("-- [envlog]")
            or trimmed.startswith("-- isfolder(")
            or trimmed.startswith("-- isfile(")
            or trimmed.startswith("-- identifyexecutor(")
            or trimmed.startswith("-- condition:")
            or trimmed.startswith("-- loadstring() of")
            or trimmed.startswith("-- run status:")
            or re.match(r"^--\\s*\\d+\\s+statements recorded", trimmed)
        ):
            continue

        clean.append(line)

    return "\\n".join(clean).lstrip("\\n")


def space(text: str) -> str:
    """Keep the upstream formatter's spacing pass (currently a no-op)."""
    # src/tidy.js currently preserves line spacing; spacing.py performs the
    # AST-aware blank-line pass after tidy() returns.
    return text


def tidy(
    text: str,
    preamble: bool = True,
    fold_code: bool = True,
) -> str:
    """Clean captured trace text before AST-aware spacing.

    The fold_code argument is retained for compatibility with traceout.py's
    call signature. Marker removal is part of the upstream tidy.js pass
    regardless of this flag.
    """
    result = strip_markers(text)
    result = strip_annotations(result)
    if preamble:
        result = strip_preamble(result)
    return space(result)
