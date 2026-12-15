"""Proof mode plumbing: sentence splitting, which passage a sentence is checked
against, the figure rule, and how model scores become verdicts.

The NLI model is stubbed here (rule 2.1.7: plumbing only). The real model is
exercised by ``test_proof_model_on_real_pairs`` (marked ``slow``: it downloads
weights) and measured on the knowledge base by ``manage.py proof-bench``.
"""

from __future__ import annotations

import pytest

from app.ai.nli import NliScore, label_indexes
from app.rag.proof import (
    as_event,
    as_trace,
    check_answer,
    citations_in,
    claim_text,
    figures,
    passage_windows,
    split_sentences,
)

PASSAGES = {
    "S1": (
        "Imaging (CT/PET scans, MRIs): In-network: 40% coinsurance after the deductible. "
        "Out-of-network: Not covered. Prior authorization may be required."
    ),
    "S2": "Preventive care/screening/immunization: No Charge in network. Specialist visit: $60 copay.",
}


def _scorer(entail: dict[str, float], default: float = 0.05):
    """A stand-in model: entailment by a keyword found in the hypothesis."""
    calls: list[tuple[str, str]] = []

    def score(pairs: list[tuple[str, str]]) -> list[NliScore]:
        calls.extend(pairs)
        out = []
        for _premise, hypothesis in pairs:
            value = next((v for k, v in entail.items() if k in hypothesis), default)
            out.append(NliScore(entailment=value, contradiction=0.9 - value if value < 0.5 else 0.01,
                                neutral=0.05))  # fmt: skip
        return out

    score.calls = calls  # type: ignore[attr-defined]
    return score


def _sentences(text: str) -> list[str]:
    return [text[a:b] for a, b in split_sentences(text)]


# -- splitting ----------------------------------------------------------------
def test_citations_stay_with_the_sentence_before_them() -> None:
    text = "MRIs are covered. [S1] You pay 40% after the deductible [S1]. Call us anytime."
    assert _sentences(text) == [
        "MRIs are covered. [S1]",
        "You pay 40% after the deductible [S1].",
        "Call us anytime.",
    ]


def test_lines_and_bullets_are_separate_sentences() -> None:
    text = "Here is what your plan says:\n- Imaging: 40% coinsurance [S1]\n- Specialist: $60 copay [S2]"
    assert _sentences(text) == [
        "Here is what your plan says:",
        "- Imaging: 40% coinsurance [S1]",
        "- Specialist: $60 copay [S2]",
    ]


def test_decimals_and_abbreviations_do_not_split() -> None:
    text = "Your share is $412.37, e.g. for an MRI at a hospital [S1]. Done."
    assert _sentences(text) == [
        "Your share is $412.37, e.g. for an MRI at a hospital [S1].",
        "Done.",
    ]


def test_spans_point_into_the_original_text() -> None:
    text = "  First sentence here [S1].\n\nSecond one is here [S2].  "
    for start, end in split_sentences(text):
        assert text[start:end] == text[start:end].strip()


def test_claim_text_drops_citations_bullets_and_markup() -> None:
    assert claim_text("- **Imaging** is covered [S1, S2].") == "Imaging is covered ."
    assert citations_in("Covered [S1; S3] and [S1].") == ["S1", "S3"]


def test_figures_are_normalised() -> None:
    assert figures("Pay $1,500.00 or 40% for <CLAIM_12> on 2 visits") == {"1500", "40%", "2"}


def test_passage_windows_keep_the_whole_passage_and_the_best_matching_rows() -> None:
    windows = passage_windows(PASSAGES["S1"], "Out-of-network imaging is not covered", limit=1)
    assert windows[0] == PASSAGES["S1"]
    assert "Not covered" in windows[1]
    assert all(window in PASSAGES["S1"] for window in windows)


# -- verdicts -------------------------------------------------------------------
def test_supported_and_unsupported_sentences() -> None:
    reply = (
        "MRIs are covered with 40% coinsurance after the deductible [S1]. "
        "Out-of-network MRIs are fully covered too [S1]."
    )
    result = check_answer(reply, PASSAGES, _scorer({"40%": 0.95}), threshold=0.5)
    assert result is not None
    first, second = result.sentences
    assert first.status == "verified" and first.label == "S1"
    assert second.status == "unsupported" and second.reason == "contradicted"
    assert result.verified == 1 and len(result.checked) == 2


def test_a_figure_missing_from_the_source_is_never_verified() -> None:
    reply = "You pay 35% coinsurance for imaging after the deductible [S1]."
    result = check_answer(reply, PASSAGES, _scorer({"coinsurance": 0.97}), threshold=0.5)
    assert result is not None
    assert result.sentences[0].status == "unsupported"
    assert result.sentences[0].reason == "figure_missing"


def test_no_charge_grounds_zero_dollars() -> None:
    reply = "Preventive care costs you $0 in network [S2]."
    result = check_answer(reply, PASSAGES, _scorer({"Preventive": 0.9}), threshold=0.5)
    assert result is not None and result.sentences[0].status == "verified"


def test_uncited_sentence_borrows_its_paragraphs_citation() -> None:
    reply = "Imaging is a covered benefit for you. You pay 40% after the deductible [S1].\nIs there anything else today?"
    result = check_answer(reply, PASSAGES, _scorer({"Imaging": 0.9, "40%": 0.9}), threshold=0.5)
    assert result is not None
    first, second, third = result.sentences
    assert first.labels == ["S1"] and first.status == "verified"
    assert second.status == "verified"
    assert third.status == "unchecked" and third.reason == "question"


def test_sentences_without_a_source_are_left_unchecked() -> None:
    reply = "Yes. I can also connect you with a person who can help."
    score = _scorer({})
    result = check_answer(reply, PASSAGES, score, threshold=0.5)
    assert result is not None
    assert [s.reason for s in result.sentences] == ["short", "no_citation"]
    assert score.calls == []  # type: ignore[attr-defined]


def test_unknown_citation_is_not_checked() -> None:
    result = check_answer(
        "Imaging is covered in network [S9].", PASSAGES, _scorer({}), threshold=0.5
    )
    assert result is not None and result.sentences[0].reason == "unknown_source"


def test_model_unavailable_returns_none() -> None:
    assert check_answer("Imaging is covered in network [S1].", PASSAGES, lambda _pairs: None,
                        threshold=0.5) is None  # fmt: skip


def test_best_window_across_cited_passages_wins() -> None:
    reply = "A specialist visit costs a $60 copay [S1, S2]."
    result = check_answer(reply, PASSAGES, _scorer({"specialist": 0.2}), threshold=0.5)
    assert result is not None and result.sentences[0].status == "unsupported"

    def by_premise(pairs: list[tuple[str, str]]) -> list[NliScore]:
        return [NliScore(0.9 if "$60" in p else 0.1, 0.05, 0.05) for p, _ in pairs]

    result = check_answer(reply, PASSAGES, by_premise, threshold=0.5)
    assert result is not None
    assert result.sentences[0].status == "verified" and result.sentences[0].label == "S2"


def test_event_is_unmasked_and_trace_stays_masked() -> None:
    reply = "Hi <PERSON_1>, imaging is covered at 40% after the deductible [S1]."
    result = check_answer(reply, PASSAGES, _scorer({"imaging": 0.9}), threshold=0.5)
    assert result is not None
    event = as_event(result, model="m", unmask=lambda t: t.replace("<PERSON_1>", "Dana"))
    assert event["sentences"][0]["text"].startswith("Hi Dana,")
    assert event["checked"] == 1 and event["verified"] == 1
    trace = as_trace(result, model="m")
    assert "text" not in trace["verdicts"][0] and "Dana" not in str(trace)


def test_label_order_is_read_from_the_model_config() -> None:
    assert label_indexes({0: "contradiction", 1: "entailment", 2: "neutral"}) == {
        "contradiction": 0, "entailment": 1, "neutral": 2,
    }  # fmt: skip
    assert label_indexes({"0": "ENTAILMENT", "1": "NEUTRAL", "2": "CONTRADICTION"})["neutral"] == 1
    with pytest.raises(ValueError):
        label_indexes({0: "negative", 1: "positive"})


@pytest.mark.slow
def test_proof_model_on_real_pairs() -> None:
    """The configured NLI model separates a supported from a contradicted sentence."""
    from app.ai.nli import load_model, predict
    from app.config import get_settings

    model, labels = load_model(get_settings().proof_model)
    good, bad = predict(model, labels, [
        (PASSAGES["S1"], "Out-of-network imaging is not covered."),
        (PASSAGES["S1"], "Out-of-network imaging is fully covered."),
    ])  # fmt: skip
    assert good.entailment > 0.5 > bad.entailment
