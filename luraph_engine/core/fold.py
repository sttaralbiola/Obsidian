"""Fallback marker cleanup used when traceout --no-tidy is selected."""
from __future__ import annotations

import re

_MARKERS = re.compile(r"--@\\S*\\n?")


def strip_markers(text: str) -> str:
    return _MARKERS.sub("", text)
