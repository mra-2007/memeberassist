"""Privacy receipt — what happened to the member's details for one answer.

Every chat answer carries a short receipt the member can read under the reply:
how many details were hidden before any AI saw the message, how many AI calls
were made and by whom, whether any value from the member's own record appeared
in what was sent, and the audit-log entry that recorded the exchange.

Nothing here is a claim made up front. Every number is counted for this
message:

* **Hidden** — the masker's own replacement counts for the message.
* **Sent to AI** — every conversation that reaches ``llm_router.complete`` for
  this message is recorded by an observer and checked, word for word, against
  the member's record (the gateway's deny-list) and every real value in the
  conversation's vault. A value found there is counted, never stored.
* **Audit** — the id and hash of the hash-chained ``message`` event.

This is a rule-based check (exact matching), not AI, and it is labelled so in
the UI. It complements the router's pattern backstop: the backstop looks for
identifier *shapes*; this looks for the member's actual values.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.gateway.llm_router import Message
from app.gateway.masking import DenyList
from app.gateway.vault import Vault

#: Values shorter than this are too common to check as whole words (initials).
MIN_VALUE_LENGTH = 3


@dataclass
class OutgoingLog:
    """Every conversation sent to a language model for one chat message."""

    calls: list[list[str]] = field(default_factory=list)

    def record(self, messages: list[Message]) -> None:
        """Observer for ``llm_router.observe``: keep the texts for the final check."""
        self.calls.append([m.content for m in messages])


def _protected_values(deny_list: DenyList, vault: Vault) -> list[str]:
    values = {value for _, value in deny_list.items}
    values.update(vault.values())
    return sorted((v for v in values if len(v.strip()) >= MIN_VALUE_LENGTH), key=len, reverse=True)


def raw_values_sent(log: OutgoingLog, deny_list: DenyList, vault: Vault) -> int:
    """Count distinct protected values that appear in any recorded AI request.

    Matching is case-insensitive and on whole words, so a member called "Ann"
    is not matched inside "annual".
    """
    texts = [text for call in log.calls for text in call]
    if not texts:
        return 0
    found = 0
    for value in _protected_values(deny_list, vault):
        pattern = re.compile(rf"(?<!\w){re.escape(value.strip())}(?!\w)", re.IGNORECASE)
        if any(pattern.search(text) for text in texts):
            found += 1
    return found


def _providers(models: Iterable[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys(str(m.get("provider")) for m in models if m.get("provider")))


def build(
    *,
    entities: dict[str, int] | None,
    log: OutgoingLog,
    deny_list: DenyList,
    vault: Vault,
    models: list[dict[str, Any]],
    tools: Iterable[str],
    audit_id: int | None,
    audit_hash: str | None,
) -> dict[str, Any]:
    """The receipt for the ``done`` event. Holds counts and names only, no values.

    Args:
        entities: The masker's counts for the member's message, by entity type.
        log: Every AI request made for this message.
        deny_list: Exact values from the member's own record.
        vault: The conversation's placeholder vault.
        models: The gateway's record of the models that answered.
        tools: Names of the tools that ran.
        audit_id: Id of the audit-log ``message`` event.
        audit_hash: Its hash.
    """
    counts = {k: int(v) for k, v in (entities or {}).items() if v}
    providers = _providers(models)
    return {
        "hidden": sum(counts.values()),
        "hidden_types": counts,
        "protected_in_chat": len(vault),
        "ai_calls": len(log.calls),
        "raw_sent_to_ai": raw_values_sent(log, deny_list, vault),
        "providers": providers,
        "local_only": bool(providers) and all(p == "ollama" for p in providers),
        "tools": list(dict.fromkeys(tools)),
        "stored": "masked",
        "audit_id": audit_id,
        "audit_hash": audit_hash[:12] if audit_hash else None,
        "check": "rule-based exact match",
    }
