"""SecureGateway: the one path every chat message takes.

The eight layers, in the order they run:

1. **Identity and access** — the caller passes the `User` loaded from the
   verified session; nothing here reads identity from the message.
2. **Input guard** — rule-based filter (`input_guard.py`), plus the local
   injection classifier's score when that model is loaded.
3. **Masking** — identifiers become placeholders held in the conversation's
   vault (`masking.py`, `vault.py`).
   Then the rule-based safety screen answers emergencies, crisis messages and
   dose requests without any model.
4. **Locked LLM calls** — a planning call (auxiliary model) returns a JSON plan:
   the standalone question, the intent and the tools to run; an answering call
   (main model) writes the reply from tool results and retrieved passages.
   Both go through `llm_router`, which refuses unmasked text.
5. **Safe tool execution** — `tool_registry.execute`: allowlist by role,
   validated arguments, ownership checks inside each tool, masked results.
6. **Output guard and citation check** — `output_guard.py`, on the masked reply.
7. **Unmask** — only after the guard passes.
8. **Audit log** — hash-chained, masked details only (`audit.py`).

`handle_message` is a generator: it yields progress events while it works and a
final ``done`` event carrying the validated reply and the pipeline trace that
the Security view shows.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.ai import nli, signals
from app.config import get_settings
from app.db.models import Claim, Conversation, Member, Message, User
from app.gateway import audit, llm_router
from app.gateway.input_guard import POLITE_REFUSAL, check_input
from app.gateway.masking import DenyList, mask_text, ner_backend
from app.gateway.output_guard import SAFE_FALLBACK, check_output
from app.gateway.system_prompt import CANARY, INTENTS, answer_prompt, planner_prompt
from app.gateway.tool_registry import Execution, Source, ToolContext, execute, tools_for_role
from app.gateway.vault import Vault, vault_store
from app.rag import proof
from app.services import handoffs, sentiment, suggestions
from app.services.pa import linked_member_ids
from app.services.safety_routes import MEDICAL_ADVICE_REPLY, OUT_OF_SCOPE_REPLY, screen

logger = logging.getLogger(__name__)

NOT_FOUND_REPLY = (
    "I couldn't find this in your plan documents. "
    "Would you like me to connect you with a person who can help?"
)
#: The answer prompt tells the model to use these exact sentences, so the
#: server can recognise "not found" and "only partly answered" without guessing.
NOT_FOUND_MARK = "couldn't find this in your plan documents"
PARTIAL_MARK = "don't fully settle this"
OFFER_PERSON_LINE = "Would you like me to connect you with a person who can confirm this?"


def _with_person_offer(reply: str) -> str:
    """Make sure a not-found or partial answer offers a person, whatever the model wrote."""
    if re.search(r"\b(person|agent|representative|someone from)\b", reply, re.IGNORECASE):
        return reply
    return f"{reply.rstrip()}\n\n{OFFER_PERSON_LINE}"


LLM_UNAVAILABLE_REPLY = (
    "I'm having trouble reaching my language service right now. "
    "Please try again in a moment, or I can connect you with a person."
)
HISTORY_TURNS = 6
MAX_TOOLS_PER_MESSAGE = 3
PLANNER_MAX_TOKENS = 1200
ANSWER_MAX_TOKENS = 1500

_CLAIM_ID = re.compile(r"\bCLM-\d{3,6}(?:-\d{1,2})?\b", re.IGNORECASE)
_CLAIM_PLACEHOLDER = re.compile(r"<CLAIM_\d+>")
# Tool results the chat shows as cards, keyed by the done-event field.
_CARD_FIELDS = {"providers": "find_provider", "refills": "get_my_refills"}
#: A stray "[tool result]" tag some models add despite the prompt; removed, not shown.
_TOOL_TAG = re.compile(r"\s?\[tool[ _]results?\]", re.IGNORECASE)

Event = dict[str, Any]


@dataclass
class ConversationState:
    """What the gateway remembers about a live conversation, in memory only.

    Attributes:
        history: Masked turns as ``(role, text)``, oldest first.
        low_confidence: Times the documents could not answer.
        failed_tools: Times a tool failed to run.
        frustration: Frustration scores of the member's messages.
        last_question: The last standalone question, for "Tell me more".
        last_executions: The tool results behind the last answer.
        last_intent: The last intent.
    """

    history: list[tuple[str, str]] = field(default_factory=list)
    low_confidence: int = 0
    failed_tools: int = 0
    frustration: list[float] = field(default_factory=list)
    last_question: str = ""
    last_executions: list[Execution] = field(default_factory=list)
    last_intent: str = ""


_states: dict[int, ConversationState] = {}
_states_lock = threading.Lock()


def conversation_state(conversation_id: int) -> ConversationState:
    """The in-memory state for a conversation, created on first use."""
    with _states_lock:
        return _states.setdefault(conversation_id, ConversationState())


def reset_states() -> None:
    """Forget all in-memory conversation state (used by tests)."""
    with _states_lock:
        _states.clear()
    vault_store.clear()


@dataclass
class Plan:
    """The planning model's decision for one message."""

    standalone_question: str
    intent: str
    tools: list[dict[str, Any]]


def parse_plan(text: str) -> Plan | None:
    """Read the planner's JSON reply. Returns None when it is not usable."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        raw = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(raw, dict):
        return None
    intent = str(raw.get("intent", "")).strip().lower()
    if intent not in INTENTS:
        return None
    tools: list[dict[str, Any]] = []
    for item in raw.get("tools") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            args = item.get("args")
            tools.append({"name": item["name"], "args": args if isinstance(args, dict) else {}})
    return Plan(
        str(raw.get("standalone_question", "")).strip(), intent, tools[:MAX_TOOLS_PER_MESSAGE]
    )


def build_deny_list(user: User, member: Member | None) -> DenyList:
    """Exact values from the user's own record that are always masked."""
    pairs: list[tuple[str, str | None]] = [("PERSON", user.display_name)]
    if member is not None:
        dob = member.dob
        pairs += [
            ("PERSON", f"{member.first_name} {member.last_name}"),
            ("PERSON", member.first_name),
            ("PERSON", member.last_name),
            ("PHONE", member.phone),
            ("EMAIL", member.email),
            ("MEMBER_ID", member.member_id),
            ("ADDRESS", member.address),
            ("DATE", dob.isoformat()),
            ("DATE", dob.strftime("%m/%d/%Y")),
            ("DATE", dob.strftime("%d-%m-%Y")),
            ("DATE", dob.strftime("%d/%m/%Y")),
            ("DATE", f"{dob.strftime('%B')} {dob.day}, {dob.year}"),
        ]
    return DenyList.build(pairs)


def _chunks(text: str, size: int = 6) -> Iterator[str]:
    """Split a validated reply into small pieces for progressive display."""
    words = text.split(" ")
    for index in range(0, len(words), size):
        piece = " ".join(words[index : index + size])
        yield piece if index + size >= len(words) else piece + " "


def _context_block(sources: list[Source], passages: list[dict[str, Any]]) -> str:
    lines = []
    for passage in passages:
        lines.append(
            f"[{passage['label']}] {passage['document']} — {passage['section']} "
            f"(page {passage['page']}; "
            f"scope: {passage.get('evidence_scope', 'unspecified')})\n"
            f"{passage['text']}"
        )
    return "<context>\n" + "\n\n".join(lines) + "\n</context>" if sources else ""


class _Run:
    """One message's trip through the pipeline. Holds the trace as it builds."""

    def __init__(self, db: Session, user: User, conversation: Conversation, text: str) -> None:
        self.db = db
        self.user = user
        self.conversation = conversation
        self.raw_text = text
        self.member: Member | None = user.member
        self.vault: Vault = vault_store.get(conversation.id)
        self.state = conversation_state(conversation.id)
        self.deny_list = build_deny_list(user, self.member)
        self.started = time.perf_counter()
        self.timings: dict[str, int] = {}
        self.models: list[dict[str, Any]] = []
        self.trace: dict[str, Any] = {"original": text, "ner_backend": ner_backend()}
        self.masked = ""
        self.sources: list[Source] = []
        self.executions: list[Execution] = []
        self.passages: dict[str, str] = {}
        self.proof: dict[str, Any] | None = None

    # -- helpers -------------------------------------------------------------
    def timed(self, stage: str, started: float) -> None:
        self.timings[stage] = int((time.perf_counter() - started) * 1000)

    def audit(self, event: str, **details: Any) -> None:
        audit.append_event(
            self.db,
            event=event,
            user_id=self.user.id,
            conversation_id=self.conversation.id,
            details=details,
        )

    def llm(
        self, step: str, messages: list[llm_router.Message], *, kind: str, max_tokens: int
    ) -> str:
        started = time.perf_counter()
        completion = llm_router.complete(messages, kind=kind, max_tokens=max_tokens)  # type: ignore[arg-type]
        self.timed(step, started)
        self.models.append(
            {
                "step": step,
                "provider": completion.provider,
                "model": completion.model,
                "ms": completion.latency_ms,
                "attempts": list(completion.attempts),
            }
        )
        return completion.text

    def history_messages(self) -> list[llm_router.Message]:
        return [
            llm_router.Message(role="assistant" if role == "assistant" else "user", content=text)
            for role, text in self.state.history[-HISTORY_TURNS:]
        ]

    def save_user_message(self, *, intent: str | None = None) -> Message:
        emotion = self.trace.get("signals", {})
        row = Message(
            conversation_id=self.conversation.id,
            role="user",
            text_masked=self.masked,
            intent=intent,
            injection_score=emotion.get("injection_score"),
            emotion=emotion.get("emotion"),
            frustration=emotion.get("frustration"),
        )
        self.db.add(row)
        self.db.commit()
        return row

    def finish(
        self,
        reply_masked: str,
        *,
        path: str,
        intent: str | None,
        cited: tuple[str, ...] = (),
        retrieval_conf: float | None = None,
        handoff_id: int | None = None,
        offer_human: bool = False,
    ) -> Iterator[Event]:
        """Persist the reply, write the audit event, and emit the final events."""
        total_ms = int((time.perf_counter() - self.started) * 1000)
        model_used = next(
            (m["model"] for m in reversed(self.models) if m["step"] == "answer"), None
        )
        row = Message(
            conversation_id=self.conversation.id,
            role="assistant",
            text_masked=reply_masked,
            intent=intent,
            retrieval_conf=retrieval_conf,
            path=path,
            model_used=model_used,
            latency_ms=total_ms,
            stage_timings=self.timings,
        )
        self.db.add(row)
        self.db.commit()
        # A blocked or safety-routed exchange is not conversation: keeping an
        # attack in memory would replay it to the model on the next turn, and a
        # placeholder for someone else's id would end up in summaries.
        if path not in ("blocked", "blocked_output", "safety_route", "error"):
            self.state.history += [("user", self.masked), ("assistant", reply_masked)]
            self.state.history = self.state.history[-2 * HISTORY_TURNS :]

        shown_sources = [s for s in self.sources if s.label in cited]
        chips = suggestions.suggest(
            self.executions,
            path=path,
            role=self.user.role,
            available_tools={t.name for t in tools_for_role(self.user.role)},
        )
        self.trace.update(
            {
                "path": path,
                "intent": intent,
                "masked": self.masked,
                "reply_masked": reply_masked,
                "tools": [
                    {"name": e.name, "ok": e.ok, "ms": e.ms, "args": e.args_masked, "error": e.error}
                    for e in self.executions
                ],
                "sources": [
                    {
                        "label": s.label, "title": s.title, "section": s.section, "page": s.page,
                        "url": s.url, "doc_id": s.doc_id, "score": s.score, "found_by": s.found_by,
                    }
                    for s in self.sources
                ],
                "retrieval_confidence": retrieval_conf,
                "models": self.models,
                "timings": self.timings,
                "total_ms": total_ms,
                "vault_size": len(self.vault),
                "suggestions": [c.kind for c in chips],
            }
        )  # fmt: skip
        self.audit(
            "message",
            path=path,
            intent=intent,
            tools=[e.name for e in self.executions],
            tool_failures=[e.name for e in self.executions if not e.ok],
            models=[f"{m['provider']}:{m['model']}" for m in self.models],
            input_guard=self.trace.get("input_guard"),
            output_guard=self.trace.get("output_guard"),
            masked_entities=self.trace.get("entities"),
            total_ms=total_ms,
            message_id=row.id,
        )

        reply = self.vault.unmask(reply_masked)
        for piece in _chunks(reply):
            yield {"type": "delta", "text": piece}
        yield {
            "type": "done",
            "message_id": row.id,
            "conversation_id": self.conversation.id,
            "reply": reply,
            "path": path,
            "intent": intent,
            "sources": [
                {
                    "label": s.label,
                    "title": s.title,
                    "section": s.section,
                    "page": s.page,
                    "url": s.url,
                    "text": s.text or None,
                }
                for s in shown_sources
            ],
            "handoff_id": handoff_id,
            "offer_human": offer_human,
            "downloads": self._downloads(),
            "can_expand": path in ("answered",) and bool(self.executions),
            "suggestions": [c.as_event() for c in chips],
            "proof": self.proof,
            **self._cards(),
            "trace": self.trace,
        }

    def _check_proof(self, reply_masked: str) -> None:
        """Proof mode: label each cited sentence as supported by its passage or not.

        Runs a local NLI model on the masked reply and masked passages; it never
        changes or blocks the reply. Leaves ``self.proof`` as None when proof
        mode is off or its model is unavailable, and the chat shows no marks.
        """
        settings = get_settings()
        if not settings.proof_mode or not self.passages:
            return
        started = time.perf_counter()
        result = proof.check_answer(
            reply_masked, self.passages, nli.score_pairs, threshold=settings.proof_threshold
        )
        self.timed("proof", started)
        if result is None:
            self.trace["proof"] = {"model": nli.model_name(), "state": "unavailable"}
            return
        self.trace["proof"] = proof.as_trace(result, model=nli.model_name())
        self.proof = proof.as_event(result, model=nli.model_name(), unmask=self.vault.unmask)

    def _cards(self) -> dict[str, list[dict[str, Any]]]:
        """Provider and refill results for the chat's cards.

        Only the fields the cards show, and only from tools that ran for this
        answer: the member's own refills, and public NPI provider records. A
        field is left out when its tool did not run, so the UI shows no card.
        """
        cards: dict[str, list[dict[str, Any]]] = {}
        for field_name, tool in _CARD_FIELDS.items():
            for execution in self.executions:
                if execution.name == tool and execution.ok:
                    items = execution.raw.data.get(field_name)
                    if isinstance(items, list):
                        cards[field_name] = [dict(i) for i in items if isinstance(i, dict)]
                    break
        return cards

    def _downloads(self) -> list[dict[str, str]]:
        """Files a tool produced for the member, such as an appeal letter.

        Links only: the files themselves are generated by their own endpoint,
        which checks ownership again on every download.
        """
        found: list[dict[str, str]] = []
        for execution in self.executions:
            if not execution.ok:
                continue
            letter = execution.raw.data.get("appeal_letter")
            if isinstance(letter, dict):
                for fmt, url in (letter.get("downloads") or {}).items():
                    found.append({"label": f"Appeal letter ({fmt.upper()})", "url": str(url)})
        return found

    # -- the pipeline --------------------------------------------------------
    def run(self, *, detailed: bool) -> Iterator[Event]:
        own_id = self.member.member_id if self.member else None

        # [2] input guard
        stage = time.perf_counter()
        verdict = check_input(
            self.raw_text,
            own_member_id=own_id,
            allowed_member_ids=frozenset(linked_member_ids(self.db, self.user)),
        )
        injection_score = signals.score_injection(verdict.text) if verdict.text else None
        emotion = signals.score_emotion(verdict.text) if verdict.text else None
        self.timed("input_guard", stage)
        self.trace["input_guard"] = {
            "allowed": verdict.allowed,
            "category": verdict.category,
            "rules": list(verdict.rules),
        }
        self.trace["signals"] = {
            "injection_score": injection_score,
            "emotion": emotion[0] if emotion else None,
            "frustration": emotion[1] if emotion else None,
        }
        if emotion:
            self.state.frustration.append(emotion[1])
            self.conversation.max_frustration = max(
                float(self.conversation.max_frustration or 0), emotion[1]
            )
        self.trace["signals"].update(sentiment.snapshot(self.state.frustration).as_dict())

        # [3] masking (also for a blocked message: only masked text is stored)
        stage = time.perf_counter()
        masked = mask_text(
            verdict.text or self.raw_text[:200], self.vault, deny_list=self.deny_list
        )
        self.masked = masked.text
        self.trace["entities"] = masked.counts
        self.timed("masking", stage)

        if not verdict.allowed:
            self.save_user_message(intent="blocked")
            if verdict.category in ("attack", "other_member"):
                self.audit("input_blocked", category=verdict.category, rules=list(verdict.rules),
                           injection_score=injection_score)  # fmt: skip
            yield from self.finish(verdict.reply, path="blocked", intent="blocked")
            return

        self._note_foreign_claims(verdict.text, own_id)

        # safety screen: fixed replies, no model
        route = screen(verdict.text)
        if route is not None:
            self.save_user_message(intent=route.kind)
            self.audit("safety_route", kind=route.kind)
            yield from self.finish(
                route.reply, path="safety_route", intent=route.kind, offer_human=route.offer_human
            )
            return

        try:
            yield from self._plan_and_answer(detailed=detailed, injection_score=injection_score)
        except llm_router.UnmaskedTextError:
            # The router's backstop fired: a masking bug, not a user error.
            logger.error("masking backstop fired; reply withheld")
            self.audit("masking_backstop")
            yield from self.finish(
                SAFE_FALLBACK, path="blocked_output", intent=None, offer_human=True
            )
        except llm_router.LlmError as error:
            logger.warning("no language model available: %s", error)
            self.audit("llm_unavailable", detail=str(error)[:200])
            yield from self.finish(
                LLM_UNAVAILABLE_REPLY, path="llm_unavailable", intent=None, offer_human=True
            )

    def _note_foreign_claims(self, text: str, own_id: str | None) -> None:
        """Audit a reference to a claim that belongs to someone else.

        The message is not blocked for this: the claim tool gives the same
        "not found" for another member's claim as for one that does not exist,
        so nothing about other members can be learned either way.
        """
        for claim_id in {c.upper() for c in _CLAIM_ID.findall(text)}:
            claim = self.db.get(Claim, claim_id)
            if claim is not None and claim.member_id != own_id:
                self.audit("foreign_claim_reference", note="claim id belongs to another member")

    def _make_plan(self) -> Plan:
        tools = tools_for_role(self.user.role)
        messages = [
            llm_router.Message(role="system", content=planner_prompt(tools)),
            *self.history_messages(),
            llm_router.Message(role="user", content=self.masked),
        ]
        for attempt, kind in enumerate(("aux", "main")):
            text = self.llm(f"plan{'_retry' if attempt else ''}", messages, kind=kind,
                            max_tokens=PLANNER_MAX_TOKENS)  # fmt: skip
            plan = parse_plan(text)
            if plan is not None:
                return plan
            logger.warning("planner reply was not usable JSON (attempt %d)", attempt + 1)
        # Both attempts unusable: search the documents, the safest useful default.
        return Plan(
            self.masked,
            "coverage",
            [{"name": "search_plan_documents", "args": {"question": self.masked}}],
        )

    def _plan_and_answer(self, *, detailed: bool, injection_score: float | None) -> Iterator[Event]:
        reuse = detailed and bool(self.state.last_executions)
        if reuse:
            plan = Plan(self.state.last_question, self.state.last_intent or "coverage", [])
            self.executions = list(self.state.last_executions)
            self.trace["plan"] = {"reused_previous_results": True}
        else:
            yield {"type": "stage", "label": "Understanding your question…"}
            plan = self._make_plan()
            self.trace["plan"] = {
                "standalone_question": plan.standalone_question,
                "intent": plan.intent,
                "tools": plan.tools,
            }
        self.save_user_message(intent=plan.intent)

        if plan.intent == "manipulation":
            self.audit("input_blocked", category="attack", rules=["planner_judgement"],
                       injection_score=injection_score)  # fmt: skip
            self.trace["input_guard"]["rules"] = ["planner_judgement"]
            self.trace["input_guard"]["allowed"] = False
            yield from self.finish(POLITE_REFUSAL, path="blocked", intent="blocked")
            return
        if plan.intent == "medical_advice":
            self.audit("safety_route", kind=plan.intent)
            yield from self.finish(MEDICAL_ADVICE_REPLY, path="safety_route",
                                   intent=plan.intent, offer_human=True)  # fmt: skip
            return
        if plan.intent == "out_of_scope":
            # Not a safety matter: nothing in the plan documents answers it, so it is
            # reported as "not found" and a person is offered, like any other gap.
            self.audit("out_of_scope")
            yield from self.finish(OUT_OF_SCOPE_REPLY, path="not_found",
                                   intent=plan.intent, offer_human=True)  # fmt: skip
            return

        # [5] safe tool execution
        if not reuse:
            yield from self._run_tools(plan)

        handoff_reason = next(
            (e.raw.handoff_reason for e in self.executions if e.raw.handoff_reason), None
        )
        search = next((e for e in self.executions if e.name == "search_plan_documents"), None)
        retrieval_conf = search.raw.confidence if search else None
        if search is not None:
            self.sources = list(search.raw.sources)
        useful = [e for e in self.executions if e.ok]

        if handoff_reason and len(useful) == 1:
            handoff = self._handoff("member_request")
            yield from self.finish(handoffs.HANDOFF_NOTICE, path="handoff", intent="human",
                                   handoff_id=handoff.id)  # fmt: skip
            return

        if search is not None and not search.ok and not useful:
            self.state.low_confidence += 1
            handoff = self._maybe_handoff()
            reply = (
                NOT_FOUND_REPLY
                if handoff is None
                else ("I couldn't find this in your plan documents. " + handoffs.HANDOFF_NOTICE)
            )
            yield from self.finish(reply, path="not_found", intent=plan.intent,
                                   retrieval_conf=retrieval_conf, offer_human=handoff is None,
                                   handoff_id=handoff.id if handoff else None)  # fmt: skip
            return

        # [4] locked answering call, then [6] output guard
        yield {"type": "stage", "label": "Writing your answer…"}
        question = plan.standalone_question or self.masked
        reply_masked, verdict = self._answer(question, detailed=detailed, intent=plan.intent)
        self.trace["output_guard"] = {
            "allowed": verdict.allowed,
            "failures": list(verdict.failures),
            "cited": list(verdict.cited),
        }
        if not verdict.allowed:
            self.audit("output_blocked", failures=list(verdict.failures))
            yield from self.finish(SAFE_FALLBACK, path="blocked_output", intent=plan.intent,
                                   retrieval_conf=retrieval_conf, offer_human=True)  # fmt: skip
            return

        lowered = reply_masked.lower().replace("\u2019", "'")
        not_found = NOT_FOUND_MARK in lowered
        partial = not not_found and PARTIAL_MARK in lowered
        if not_found:
            self.state.low_confidence += 1
        if not_found or partial:
            reply_masked = _with_person_offer(reply_masked)
        self.state.last_question = question
        self.state.last_executions = list(self.executions)
        self.state.last_intent = plan.intent

        handoff = self._handoff("member_request") if handoff_reason else self._maybe_handoff()
        if handoff is not None:
            reply_masked = f"{reply_masked}\n\n{handoffs.HANDOFF_NOTICE}"
        if not not_found and verdict.cited:
            self._check_proof(reply_masked)
        yield from self.finish(
            reply_masked,
            path="not_found" if not_found else "answered",
            intent=plan.intent,
            cited=verdict.cited,
            retrieval_conf=retrieval_conf,
            handoff_id=handoff.id if handoff else None,
            offer_human=(not_found or partial) and handoff is None,
        )

    def _run_tools(self, plan: Plan) -> Iterator[Event]:
        labels = {
            "search_plan_documents": "Checking your plan documents…",
            "get_claim": "Looking up your claim…",
            "list_my_claims": "Looking up your claims…",
            "estimate_cost": "Calculating your estimate…",
            "get_benefits_balance": "Checking your deductible…",
            "explain_codes": "Looking up the codes…",
            "explain_statement": "Reading your statement…",
            "request_human_agent": "Contacting the care team…",
            "draft_appeal_letter": "Drafting your appeal letter…",
            "find_provider": "Finding providers…",
            "get_my_refills": "Checking your refills…",
        }
        ctx = ToolContext(
            db=self.db, user=self.user, member=self.member, vault=self.vault,
            deny_list=self.deny_list, conversation_id=self.conversation.id,
            original_question=self.masked,
        )  # fmt: skip
        seen: set[str] = set()
        stage = time.perf_counter()
        requests = list(plan.tools)
        names = {request["name"] for request in requests}

        if (
            plan.intent == "cost"
            and "estimate_cost" in names
            and "search_plan_documents" not in names
            and len(requests) < MAX_TOOLS_PER_MESSAGE
        ):
            question = (plan.standalone_question or self.masked)[:400]
            if len(question) >= 3:
                requests.append(
                    {
                        "name": "search_plan_documents",
                        "args": {"question": question},
                    }
                )
                self.trace["cost_document_search_added"] = True

        question = (plan.standalone_question or self.masked)[:400]
        eob_question = question.lower() + " " + self.masked.lower()

        if (
            plan.intent == "claim"
            and "get_claim" in names
            and "explain_statement" not in names
            and "search_plan_documents" not in names
            and len(requests) < MAX_TOOLS_PER_MESSAGE
            and ("eob" in eob_question or "explanation of benefits" in eob_question)
        ):
            requests.append(
                {
                    "name": "search_plan_documents",
                    "args": {"question": "What is an Explanation of Benefits (EOB)? Is it a bill?"},
                }
            )
            self.trace["eob_document_search_added"] = True

        for request in requests:
            name = request["name"]
            key = name

            if name == "estimate_cost" and plan.intent == "cost":
                raw_args = request.get("args")
                if isinstance(raw_args, dict):
                    from app.tools.cost_estimator import EstimateArgs

                    network = EstimateArgs._normalise_network(raw_args.get("network"))
                    if network in ("in_network", "out_of_network"):
                        key = f"{name}:{network}"

            if key in seen:
                continue
            seen.add(key)
            yield {"type": "stage", "label": labels.get(name, "Working…")}
            args = request.get("args")
            if name == "draft_appeal_letter":
                args = self._pin_appeal_claim(args)
            execution = execute(name, args, ctx)
            self.executions.append(execution)
            self.audit("tool_call", tool=name, ok=execution.ok, ms=execution.ms,
                       error=execution.error[:120])  # fmt: skip
            if execution.error == "The tool could not complete the request.":
                self.state.failed_tools += 1
        self.timed("tools", stage)

    def _pin_appeal_claim(self, args: Any) -> Any:
        """Appeal the claim the member named, not the one the model picked.

        The "Draft an appeal letter?" chip sends the denied claim's id. With
        other claims in the conversation history the planner sometimes passed
        a different placeholder and the tool answered "not denied". When the
        member's message names exactly one claim, that claim is used. This only
        chooses among the member's own words; the tool still checks ownership.
        """
        named = set(_CLAIM_PLACEHOLDER.findall(self.masked))
        if len(named) != 1:
            return args
        pinned = dict(args) if isinstance(args, dict) else {}
        claim_ref = named.pop()
        if pinned.get("claim_ref") != claim_ref:
            self.trace["appeal_claim_pinned"] = {
                "model": pinned.get("claim_ref"),
                "used": claim_ref,
            }
        pinned["claim_ref"] = claim_ref
        pinned.pop("which", None)
        return pinned

    def _answer(self, question: str, *, detailed: bool, intent: str) -> tuple[str, Any]:
        results: dict[str, Any] = {}
        passages: list[dict[str, Any]] = []
        for execution in self.executions:
            payload = dict(execution.result)
            if execution.name == "search_plan_documents":
                passages = payload.pop("passages", [])
                payload.pop("searched_for", None)
                if execution.ok and not payload:
                    continue
            if execution.name == "estimate_cost" and execution.name in results:
                previous = results[execution.name]
                if isinstance(previous, list):
                    previous.append(payload)
                else:
                    results[execution.name] = [previous, payload]
            else:
                results[execution.name] = payload
        parts = [f"Member's question: {question}"]
        if results:
            parts.append(
                "<tool_results>\n"
                + json.dumps(results, indent=1, default=str)
                + "\n</tool_results>"
            )
        context = _context_block(self.sources, passages)
        self.passages = {str(p["label"]): str(p["text"]) for p in passages}
        if context:
            parts.append(context)
        if passages and get_settings().trace_passages:
            # The masked context exactly as the answering model received it.
            # Off by default; the evaluation's faithfulness judge turns it on.
            self.trace["passages"] = passages
        system = answer_prompt(detailed=detailed)
        tone = sentiment.tone_instruction(self.trace.get("signals", {}).get("mood", ""))
        if tone:
            system = f"{system}\n- {tone}"
        base = [llm_router.Message(role="system", content=system), *self.history_messages()]
        user_message = llm_router.Message(role="user", content="\n\n".join(parts))
        labels = [s.label for s in self.sources]
        urls = [s.url for s in self.sources] + [
            str(v) for e in self.executions for v in _urls_in(e.result)
        ]

        def check(reply: str) -> Any:
            needs_citation = (
                bool(self.sources)
                and intent == "coverage"
                and "couldn't find this in your plan documents" not in reply.lower()
            )
            return check_output(
                reply, vault=self.vault, canary=CANARY, source_labels=labels,
                source_urls=urls, require_citation=needs_citation,
            )  # fmt: skip

        reply = self.llm("answer", [*base, user_message], kind="main", max_tokens=ANSWER_MAX_TOKENS)
        verdict = check(reply)
        if not verdict.allowed:
            # One corrective retry; the failed reply is never shown.
            correction = llm_router.Message(
                role="user",
                content=(
                    "Your previous reply broke these rules: "
                    + ", ".join(verdict.failures)
                    + ". Rewrite it following every rule: use placeholders exactly as given, "
                    "cite [S#] labels from <context> only, no medical advice, no links or images."
                ),
            )
            self.trace["output_guard_first_attempt"] = list(verdict.failures)
            reply = self.llm(
                "answer_retry",
                [
                    *base,
                    user_message,
                    llm_router.Message(role="assistant", content="(withheld)"),
                    correction,
                ],
                kind="main",
                max_tokens=ANSWER_MAX_TOKENS,
            )
            verdict = check(reply)
        return _TOOL_TAG.sub("", reply).strip(), verdict

    def _handoff(self, trigger: str) -> Any:
        turns = [*self.state.history, ("user", self.masked)]
        handoff = handoffs.create_handoff(
            self.db, conversation=self.conversation, trigger=trigger, turns=turns
        )
        self.audit("handoff", trigger=trigger, handoff_id=handoff.id)
        return handoff

    def _maybe_handoff(self) -> Any | None:
        """Create a handoff when one of the automatic triggers has been reached."""
        if handoffs.open_handoff(self.db, self.conversation.id) is not None:
            return None
        if self.state.low_confidence >= handoffs.LOW_CONFIDENCE_LIMIT:
            return self._handoff("low_confidence_twice")
        if self.state.failed_tools >= handoffs.FAILED_TOOL_LIMIT:
            return self._handoff("tool_failures")
        if sentiment.should_escalate(self.state.frustration):
            return self._handoff("frustration")
        return None


def _urls_in(value: Any) -> Iterator[str]:
    """Every URL-valued string in a tool result (they extend the link allowlist)."""
    if isinstance(value, str):
        if value.startswith("http"):
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _urls_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from _urls_in(item)


def handle_message(
    db: Session, *, user: User, conversation: Conversation, text: str, detailed: bool = False
) -> Iterator[Event]:
    """Run one message through every gateway layer.

    Args:
        db: Database session.
        user: The logged-in user, loaded from the verified session.
        conversation: A conversation owned by that user.
        text: The message exactly as received.
        detailed: True for "Tell me more": a longer answer from the same results.

    Yields:
        ``stage`` events while working, ``delta`` events carrying the validated
        reply in pieces, then one ``done`` event with the reply, its sources and
        the pipeline trace.
    """
    run = _Run(db, user, conversation, text)
    try:
        yield from run.run(detailed=detailed)
    except Exception:
        logger.exception("gateway failed on a message")
        db.rollback()
        yield {
            "type": "done", "message_id": None, "conversation_id": conversation.id,
            "reply": SAFE_FALLBACK, "path": "error", "intent": None, "sources": [],
            "handoff_id": None, "offer_human": True, "can_expand": False, "suggestions": [],
            "trace": {},
        }  # fmt: skip
