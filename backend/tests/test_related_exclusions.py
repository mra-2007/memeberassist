"""General exclusion retrieval must preserve plan isolation and uncertainty."""

from types import SimpleNamespace
from unittest.mock import patch

from app.rag.answer import _select_related_exclusions


def make_hit(chunk_id, plan_id, text, doc_type="sbc"):
    return SimpleNamespace(
        chunk=SimpleNamespace(
            chunk_id=chunk_id,
            plan_id=plan_id,
            doc_type=doc_type,
            text=text,
        )
    )


HEADING = "Services your plan generally does not cover:\n"


def test_selects_own_plan_exclusions():
    own = make_hit("own", "P1", HEADING + "- Example service")
    with patch("app.rag.retrieve.plan_passages", return_value=[own]):
        results, evidence = _select_related_exclusions([], {}, plan_id="P1", top_k=5)

    assert results == [own]
    assert evidence == {"general plan exclusions": "own"}


def test_rejects_other_plan_and_shared_exclusions():
    candidates = [
        make_hit("other", "P2", HEADING + "- Example service"),
        make_hit("shared", "ALL", HEADING + "- Example service"),
    ]
    with patch("app.rag.retrieve.plan_passages", return_value=candidates):
        results, evidence = _select_related_exclusions([], {}, plan_id="P1", top_k=5)

    assert results == []
    assert evidence == {}


def test_rejects_passage_without_exclusion_heading():
    own = make_hit("own", "P1", "General benefit information.")
    with patch("app.rag.retrieve.plan_passages", return_value=[own]):
        results, evidence = _select_related_exclusions([], {}, plan_id="P1", top_k=5)

    assert results == []
    assert evidence == {}


def test_preserves_existing_evidence():
    direct = make_hit("direct", "P1", "Verified benefit information.")
    exclusion = make_hit("excluded", "P1", HEADING + "- Example service")

    with patch("app.rag.retrieve.plan_passages", return_value=[exclusion]):
        results, evidence = _select_related_exclusions(
            [direct], {"benefit": "direct"}, plan_id="P1", top_k=1
        )

    assert results == [direct]
    assert evidence == {"benefit": "direct"}


def test_does_not_duplicate_existing_passage():
    own = make_hit("own", "P1", HEADING + "- Example service")

    with patch("app.rag.retrieve.plan_passages") as lookup:
        results, evidence = _select_related_exclusions([own], {}, plan_id="P1", top_k=5)

    lookup.assert_not_called()
    assert results == [own]
    assert evidence == {"general plan exclusions": "own"}
