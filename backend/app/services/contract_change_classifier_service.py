"""Classify a function-signature change as breaking / compatible / deprecated
(QA Oracle Phase 2, Task 2.1).

Conservative by design: an unparseable signature falls back to ``compatible``
rather than raising.
"""

from __future__ import annotations

import re
from typing import Any

BREAKING = "breaking"
COMPATIBLE = "compatible"
DEPRECATED = "deprecated"

_DEPRECATION_MARKERS = (
    "@deprecated",
    "@deprecation",
    "# deprecated",
    "// deprecated",
    "deprecationwarning",
)

_PARENS_RE = re.compile(r"\(([^)]*)\)")


class ContractChangeClassifier:
    """Compare two canonical signatures and label the contract impact."""

    def __init__(self, symbol_extractor: Any = None) -> None:
        # Kept for the DI contract; signature parsing here is self-contained.
        self.symbol_extractor = symbol_extractor

    def classify_change(
        self, old_signature: str, new_signature: str, code_context: str = ""
    ) -> dict[str, Any]:
        if _has_deprecation_marker(code_context):
            return {
                "change_kind": DEPRECATED,
                "reason": "deprecation marker found in code context",
                "details": {},
            }

        old = _parse_signature(old_signature)
        new = _parse_signature(new_signature)
        if old is None or new is None:
            return {
                "change_kind": COMPATIBLE,
                "reason": "signature could not be parsed; assuming compatible",
                "details": {},
            }

        if old == new:
            return {
                "change_kind": COMPATIBLE,
                "reason": "signature unchanged",
                "details": {},
            }

        old_params, new_params = old["params"], new["params"]
        old_names = [p["name"] for p in old_params]
        new_names = [p["name"] for p in new_params]

        removed = [n for n in old_names if n not in new_names]
        added = [p for p in new_params if p["name"] not in old_names]
        required_added = [p["name"] for p in added if not p["optional"]]
        type_changed = [
            op["name"]
            for op in old_params
            for np in new_params
            if op["name"] == np["name"]
            and op["type"]
            and np["type"]
            and op["type"] != np["type"]
        ]
        return_changed = (old["return_type"] or "") != (new["return_type"] or "")

        details = {
            "params_added": [p["name"] for p in added],
            "params_removed": removed,
            "params_required_added": required_added,
            "param_types_changed": type_changed,
            "return_type_changed": return_changed,
            "old_return_type": old["return_type"],
            "new_return_type": new["return_type"],
        }

        reasons: list[str] = []
        if required_added:
            reasons.append(f"required parameter(s) added: {', '.join(required_added)}")
        if removed:
            reasons.append(f"parameter(s) removed: {', '.join(removed)}")
        if type_changed:
            reasons.append(f"parameter type(s) changed: {', '.join(type_changed)}")
        if return_changed:
            reasons.append(
                "return type changed: "
                f"{old['return_type'] or 'none'} -> {new['return_type'] or 'none'}"
            )

        if reasons:
            return {
                "change_kind": BREAKING,
                "reason": "; ".join(reasons),
                "details": details,
            }
        return {
            "change_kind": COMPATIBLE,
            "reason": "signature changed without breaking the contract",
            "details": details,
        }


def _has_deprecation_marker(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _DEPRECATION_MARKERS)


def _parse_signature(signature: str) -> dict[str, Any] | None:
    if not signature or "(" not in signature:
        return None
    match = _PARENS_RE.search(signature)
    if match is None:
        return None

    param_str = match.group(1).strip()
    after = signature[match.end():].strip()
    return_type: str | None = None
    if after.startswith("->"):
        return_type = after[2:].strip() or None
    elif after.startswith(":"):
        return_type = after[1:].strip() or None

    params = [_parse_param(raw) for raw in _split_params(param_str)] if param_str else []
    return {"params": params, "return_type": return_type}


def _split_params(param_str: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in param_str:
        if char in "[(<{":
            depth += 1
        elif char in "])>}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current).strip())
    return [p for p in parts if p and p not in ("self", "cls", "*", "/")]


def _parse_param(raw: str) -> dict[str, Any]:
    optional = "=" in raw
    head = raw.split("=", 1)[0].strip()
    name, ptype = head, None
    if ":" in head:  # python: name: type
        name, ptype = (x.strip() for x in head.split(":", 1))
    elif " " in head:  # java: type name
        bits = head.split()
        name, ptype = bits[-1], " ".join(bits[:-1])
    name = name.lstrip("*").strip()
    return {"name": name, "type": (ptype or None), "optional": optional}


__all__ = ["ContractChangeClassifier", "BREAKING", "COMPATIBLE", "DEPRECATED"]
