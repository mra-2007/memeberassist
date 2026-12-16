"""Tool allowlist and safe execution — security layer 5.

The language model cannot touch the database or an external API. It can only
*ask* for one of the tools registered here, by name, with arguments. This
module then:

1. checks the tool is on the allowlist **for the user's role**;
2. resolves placeholders in the arguments back to real values (the model only
   ever saw ``<CLAIM_1>``) and validates them with the tool's Pydantic model;
3. runs the tool with a context whose identity comes from the verified session
   — a tool has no argument through which a caller could name another member;
4. masks the result before it goes back to the model.

Authorization on individual records (does this claim belong to this member?)
lives in each tool, next to the query, where it cannot be forgotten.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.db.models import Member, User
from app.gateway.masking import DenyList, mask_value
from app.gateway.vault import Vault

logger = logging.getLogger(__name__)


@dataclass
class ToolContext:
    """Who is asking, taken from the verified session — never from the model.

    Attributes:
        db: Database session.
        user: The logged-in user row.
        member: The member record linked to that user, if the user is a member.
        vault: The conversation's placeholder vault.
        deny_list: Exact values from the user's record to mask in results.
        conversation_id: The conversation this call belongs to.
    """

    db: Session
    user: User
    member: Member | None
    vault: Vault
    deny_list: DenyList
    conversation_id: int | None = None
    original_question: str = ""


@dataclass
class Source:
    """A retrieved document passage offered to the model as evidence.

    Attributes:
        label: ``S1``, ``S2`` … as cited in the answer.
        title: Document title for the citation chip.
        section: Section heading.
        page: Page number in the source.
        url: Public URL of the source.
        doc_id: Knowledge-base document id.
        score: Reranker score, shown in the Security view.
        found_by: ``vector``, ``bm25`` or ``both``.
        text: The passage text, shown to the member when they open a citation.
    """

    label: str
    title: str
    section: str
    page: int
    url: str
    doc_id: str
    score: float | None = None
    found_by: str = ""
    text: str = ""


@dataclass
class ToolResult:
    """What a tool returns to the gateway.

    Attributes:
        ok: False when the tool could not do what was asked.
        data: JSON-like result. Masked by ``execute`` before the model sees it.
        sources: Document passages behind the result, if any.
        error: A short, user-safe reason when ``ok`` is False.
        confidence: Retrieval confidence, when the tool searched documents.
        handoff_reason: Set when the tool asks for a human to take over.
    """

    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    sources: list[Source] = field(default_factory=list)
    error: str = ""
    confidence: float | None = None
    answerable: bool | None = None
    handoff_reason: str | None = None


@dataclass(frozen=True)
class Tool:
    """One registered tool.

    Attributes:
        name: The name the model uses.
        description: What it does, shown to the model.
        args_model: Pydantic model validating the arguments.
        roles: Roles allowed to call it.
        handler: The implementation.
    """

    name: str
    description: str
    args_model: type[BaseModel]
    roles: frozenset[str]
    handler: Callable[[ToolContext, Any], ToolResult]

    def signature(self) -> str:
        """One line describing the tool and its arguments for the planner prompt."""
        props = self.args_model.model_json_schema().get("properties", {})
        required = set(self.args_model.model_json_schema().get("required", []))
        parts = []
        for arg, spec in props.items():
            kind = spec.get("type") or "value"
            note = spec.get("description", "")
            optional = "" if arg in required else ", optional"
            parts.append(f'"{arg}" ({kind}{optional}{": " + note if note else ""})')
        return f"- {self.name}: {self.description} Arguments: {'; '.join(parts) or 'none'}."


_REGISTRY: dict[str, Tool] = {}
REJECTED_TOOL_NAME = "rejected_tool"


def register(tool: Tool) -> Tool:
    """Add a tool to the allowlist. Registering the same name twice is a bug."""
    if tool.name == REJECTED_TOOL_NAME:
        raise ValueError("The rejected tool label is reserved.")
    if tool.name in _REGISTRY and _REGISTRY[tool.name] is not tool:
        raise ValueError(f"Tool {tool.name!r} is already registered")
    _REGISTRY[tool.name] = tool
    return tool


def tools_for_role(role: str) -> list[Tool]:
    """The allowlist for one role, in registration order."""
    _ensure_loaded()
    return [tool for tool in _REGISTRY.values() if role in tool.roles]


def canonical_tool_name(name: str) -> str:
    """Allow only registry names or the fixed rejection label in metadata."""
    _ensure_loaded()
    return name if name in _REGISTRY else REJECTED_TOOL_NAME


def _ensure_loaded() -> None:
    """Import the tool modules so their ``register`` calls have run."""
    import app.tools

    # Registered here rather than in app/tools/__init__.py, which teammates'
    # tool branches also edit, so their merges stay conflict-free.
    import app.tools.statements  # noqa: F401


def _resolve_placeholders(value: Any, vault: Vault) -> Any:
    if isinstance(value, str):
        return vault.resolve(value) if value.strip().startswith("<") else vault.unmask(value)
    if isinstance(value, dict):
        return {k: _resolve_placeholders(v, vault) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_placeholders(v, vault) for v in value]
    return value


@dataclass
class Execution:
    """Record of one tool call, for the trace and the audit log.

    Attributes:
        name: Registered tool or the fixed rejection label.
        ok: Whether it succeeded.
        result: The result as given to the model (masked).
        raw: The unmasked result, kept server-side for the gateway only.
        args_masked: The arguments as the model sent them (placeholders intact).
        error: Why it failed, if it did.
        ms: Wall-clock milliseconds.
    """

    name: str
    ok: bool
    result: dict[str, Any]
    raw: ToolResult
    args_masked: dict[str, Any]
    error: str = ""
    ms: int = 0


def execute(name: str, args: dict[str, Any] | None, ctx: ToolContext) -> Execution:
    """Validate, authorize and run one tool call requested by the model.

    Never raises for a bad request: an unknown tool, a role without access or
    invalid arguments come back as a failed ``Execution`` so the model can be
    told and the event can be audited.
    """
    _ensure_loaded()
    started = time.perf_counter()
    args_masked = dict(args or {})

    def failed(reason: str, *, rejected: bool = False) -> Execution:
        return Execution(
            name=REJECTED_TOOL_NAME if rejected else name,
            ok=False,
            result={"ok": False, "error": reason},
            raw=ToolResult(ok=False, error=reason),
            args_masked={} if rejected else args_masked,
            error=reason,
            ms=int((time.perf_counter() - started) * 1000),
        )

    tool = _REGISTRY.get(name)
    if tool is None:
        return failed("That tool does not exist.", rejected=True)
    if ctx.user.role not in tool.roles:
        logger.warning("role %s requested a tool outside its allowlist", ctx.user.role)
        return failed("That tool is not available for this account.", rejected=True)

    try:
        parsed = tool.args_model.model_validate(_resolve_placeholders(args_masked, ctx.vault))
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        return failed(f"Invalid arguments ({problems}).")

    try:
        raw = tool.handler(ctx, parsed)
    except Exception:
        logger.exception("tool %s failed", name)
        ctx.db.rollback()
        return failed("The tool could not complete the request.")

    payload: dict[str, Any] = {"ok": raw.ok, **raw.data}
    if raw.error:
        payload["error"] = raw.error
    masked = mask_value(payload, ctx.vault, deny_list=ctx.deny_list)
    return Execution(
        name=name,
        ok=raw.ok,
        result=masked,
        raw=raw,
        args_masked=args_masked,
        error=raw.error,
        ms=int((time.perf_counter() - started) * 1000),
    )
