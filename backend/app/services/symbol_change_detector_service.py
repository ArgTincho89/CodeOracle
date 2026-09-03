"""AST-level symbol change detection for QA Oracle Phase 1.

Given two lists of :class:`~app.services.symbol_extractor_service.Symbol`
(one from the baseline, one from the branch), this service identifies added,
removed and modified symbols.  A symbol is considered *modified* when its
canonical signature differs between versions; an implementation-only change
with an identical signature is intentionally **not** flagged.
"""

from __future__ import annotations

from collections import namedtuple
from typing import Sequence

from app.services.symbol_extractor_service import Symbol, SymbolExtractorService

SymbolChange = namedtuple(
    "SymbolChange",
    ["name", "type", "old_signature", "new_signature", "signature_changed"],
)

CHANGE_ADDED = "added"
CHANGE_REMOVED = "removed"
CHANGE_MODIFIED = "modified"

_CHANGE_TYPES = frozenset({CHANGE_ADDED, CHANGE_REMOVED, CHANGE_MODIFIED})


class SymbolChangeDetector:
    """Diff two versions of a symbol set into structural changes.

    This service is stateless and depends only on a
    :class:`SymbolExtractorService` (retained for the design's dependency
    contract, though no parsing is required to compare already-extracted
    symbols).
    """

    def __init__(self, symbol_extractor: SymbolExtractorService | None = None) -> None:
        self.symbol_extractor = symbol_extractor

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def detect_changes(
        self, old_symbols: Sequence[Symbol], new_symbols: Sequence[Symbol]
    ) -> list[SymbolChange]:
        """Return the list of structural changes between two symbol sets.

        Parameters
        ----------
        old_symbols:
            Symbols extracted from the baseline.
        new_symbols:
            Symbols extracted from the branch.

        Returns
        -------
        list[SymbolChange]
            One entry per added, removed or signature-modified symbol.  Results
            are deterministic, sorted by symbol name.
        """
        old_index = {_key(symbol): symbol for symbol in old_symbols}
        new_index = {_key(symbol): symbol for symbol in new_symbols}

        changes: list[SymbolChange] = []

        # Removed + modified: iterate over the old set.
        for key, old_symbol in old_index.items():
            if key not in new_index:
                changes.append(self._removed(old_symbol))
                continue
            new_symbol = new_index[key]
            if old_symbol.signature != new_symbol.signature:
                changes.append(self._modified(old_symbol, new_symbol))

        # Added: iterate over the new set.
        for key, new_symbol in new_index.items():
            if key not in old_index:
                changes.append(self._added(new_symbol))

        changes.sort(key=lambda c: c.name)
        return changes

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _removed(symbol: Symbol) -> SymbolChange:
        return SymbolChange(
            name=symbol.name,
            type=CHANGE_REMOVED,
            old_signature=symbol.signature,
            new_signature=None,
            signature_changed=True,
        )

    @staticmethod
    def _added(symbol: Symbol) -> SymbolChange:
        return SymbolChange(
            name=symbol.name,
            type=CHANGE_ADDED,
            old_signature=None,
            new_signature=symbol.signature,
            signature_changed=True,
        )

    @staticmethod
    def _modified(old_symbol: Symbol, new_symbol: Symbol) -> SymbolChange:
        return SymbolChange(
            name=old_symbol.name,
            type=CHANGE_MODIFIED,
            old_signature=old_symbol.signature,
            new_signature=new_symbol.signature,
            signature_changed=old_symbol.signature != new_symbol.signature,
        )


def _key(symbol: Symbol) -> tuple[str, str]:
    """Identity of a symbol for diffing (name + kind).

    A signature change on the same name+kind is surfaced as *modified*, so the
    signature itself is deliberately excluded from the key.
    """
    return (symbol.name, symbol.type or "")


__all__ = [
    "SymbolChange",
    "SymbolChangeDetector",
    "CHANGE_ADDED",
    "CHANGE_REMOVED",
    "CHANGE_MODIFIED",
]
