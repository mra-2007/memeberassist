"""Human handoff tool: the model asks for a person to take over.

The tool itself only records the request. Creating the handoff row and writing
its summary is the gateway's job (`app/services/handoffs.py`), because the same
thing happens for the other triggers — low confidence, repeated failures,
frustration — that no model asked for.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.gateway.tool_registry import Tool, ToolContext, ToolResult, register


class HandoffArgs(BaseModel):
    """Arguments for ``request_human_agent``."""

    reason: str = Field(default="member asked for a person", max_length=200, description="why")


def request_human_agent(_: ToolContext, args: HandoffArgs) -> ToolResult:
    """Ask for a human agent to take over this conversation."""
    return ToolResult(
        ok=True,
        data={"handoff": "requested", "note": "A care team agent will pick this up."},
        handoff_reason=args.reason or "member asked for a person",
    )


register(
    Tool(
        name="request_human_agent",
        description="Hand the conversation to a human agent. Use when the member asks for a person.",
        args_model=HandoffArgs,
        roles=frozenset({"member", "provider"}),
        handler=request_human_agent,
    )
)
