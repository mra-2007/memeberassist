"""The placeholder vault: the only place a real value and its placeholder meet.

Security layer 3. The masker replaces an identifier with a placeholder such as
``<PERSON_1>`` or ``<CLAIM_1>``; this module remembers which real value each
placeholder stands for so the reply can be unmasked (layer 7) after the output
guard has passed it.

The vault lives in server memory only. It is never logged, never written to the
database and never sent to a language model. One vault belongs to one
conversation, so the same value always gets the same placeholder within it, and
a placeholder from one conversation means nothing in another.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

#: Shape of every placeholder the masker can produce.
PLACEHOLDER_PATTERN = re.compile(r"<([A-Z_]+)_(\d+)>")

#: How long an idle conversation's vault is kept.
VAULT_TTL_SECONDS = 2 * 60 * 60


@dataclass
class Vault:
    """Placeholder map for one conversation."""

    _by_value: dict[tuple[str, str], str] = field(default_factory=dict)
    _by_placeholder: dict[str, str] = field(default_factory=dict)
    _counters: dict[str, int] = field(default_factory=dict)

    def placeholder_for(self, entity_type: str, value: str) -> str:
        """Return the placeholder for a value, creating it on first sight.

        Matching ignores case and surrounding whitespace, so "CLM-4521" and
        "clm-4521" share one placeholder; the first spelling seen is the one
        restored on unmasking.
        """
        key = (entity_type, " ".join(value.split()).casefold())
        existing = self._by_value.get(key)
        if existing is not None:
            return existing
        number = self._counters.get(entity_type, 0) + 1
        self._counters[entity_type] = number
        placeholder = f"<{entity_type}_{number}>"
        self._by_value[key] = placeholder
        self._by_placeholder[placeholder] = value.strip()
        return placeholder

    def value_of(self, placeholder: str) -> str | None:
        """The real value behind a placeholder, or None if this vault never made it."""
        return self._by_placeholder.get(placeholder)

    def resolve(self, text: str) -> str:
        """Return ``text`` itself if it is a known placeholder's value, else unchanged.

        Used on tool arguments: the model passes ``<CLAIM_1>`` and the tool
        needs the real claim id.
        """
        return self._by_placeholder.get(text.strip(), text.strip())

    def unmask(self, text: str) -> str:
        """Replace every placeholder this vault knows with its real value."""

        def swap(match: re.Match[str]) -> str:
            return self._by_placeholder.get(match.group(0), match.group(0))

        return PLACEHOLDER_PATTERN.sub(swap, text)

    def unknown_placeholders(self, text: str) -> list[str]:
        """Placeholder-shaped tokens in ``text`` that this vault did not create."""
        return sorted(
            {m.group(0) for m in PLACEHOLDER_PATTERN.finditer(text)} - set(self._by_placeholder)
        )

    def values(self) -> tuple[str, ...]:
        """Every real value this vault holds (for the privacy receipt's check)."""
        return tuple(self._by_placeholder.values())

    def __len__(self) -> int:
        return len(self._by_placeholder)


@dataclass
class _Entry:
    vault: Vault
    last_used: float


class VaultStore:
    """Process-wide store of vaults, one per conversation, with a TTL."""

    def __init__(self, ttl_seconds: int = VAULT_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._entries: dict[int, _Entry] = {}
        self._lock = threading.Lock()

    def get(self, conversation_id: int) -> Vault:
        """The vault for a conversation, created if absent or expired."""
        now = time.monotonic()
        with self._lock:
            self._evict(now)
            entry = self._entries.get(conversation_id)
            if entry is None:
                entry = _Entry(Vault(), now)
                self._entries[conversation_id] = entry
            entry.last_used = now
            return entry.vault

    def peek(self, conversation_id: int) -> Vault | None:
        """The vault if it is still in memory, without creating one."""
        with self._lock:
            entry = self._entries.get(conversation_id)
            return entry.vault if entry else None

    def drop(self, conversation_id: int) -> None:
        """Forget a conversation's vault."""
        with self._lock:
            self._entries.pop(conversation_id, None)

    def clear(self) -> None:
        """Forget every vault (used by tests)."""
        with self._lock:
            self._entries.clear()

    def _evict(self, now: float) -> None:
        expired = [cid for cid, e in self._entries.items() if now - e.last_used > self._ttl]
        for cid in expired:
            del self._entries[cid]


vault_store = VaultStore()
