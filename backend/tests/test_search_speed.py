"""Speed-ups on the document-search path change speed only, never results.

- A repeated search is served from memory, and only for the same plan.
- The BM25 index is unpickled once and reloaded when the file changes.
- The ONNX reranker engine gives the same scores as the PyTorch one. Checked
  here on tiny, randomly initialised models of the same two architectures
  (BERT, and XLM-RoBERTa, which bge-reranker-base is); the real model is checked
  on the real index with ``manage.py eval-retrieval``.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Before anything imports openvino: its usage telemetry stays off in tests too.
os.environ["OPENVINO_TELEMETRY_OPTOUT"] = "1"

pytest.importorskip("chromadb")
pytest.importorskip("rank_bm25")

from app.rag import index_store, retrieve
from tests.test_rag_retrieval import HERO_PLAN, OTHER_PLAN, make_chunk, make_result


@pytest.fixture
def counted_search(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str | None]]:
    """Replace the real search with one that records each call."""
    calls: list[tuple[str, str | None]] = []

    def fake(query: str, *, plan_id: str | None, **_: object) -> list[retrieve.Retrieved]:
        calls.append((query, plan_id))
        return [
            make_result(make_chunk(f"{plan_id}-{len(calls)}", plan_id=plan_id or "ALL"), rerank=0.9)
        ]

    monkeypatch.setattr(retrieve, "_retrieve_uncached", fake)
    monkeypatch.setattr(retrieve, "_index_stamp", lambda: 1.0)
    retrieve.clear_result_cache()
    yield calls
    retrieve.clear_result_cache()


class TestRepeatedSearch:
    def test_the_same_question_is_searched_once(self, counted_search: list) -> None:
        first = retrieve.retrieve("Is a knee MRI covered?", plan_id=HERO_PLAN)
        second = retrieve.retrieve("Is a knee MRI covered?", plan_id=HERO_PLAN)
        assert counted_search == [("Is a knee MRI covered?", HERO_PLAN)]
        assert first == second

    def test_another_plan_never_gets_a_remembered_result(self, counted_search: list) -> None:
        mine = retrieve.retrieve("Is a knee MRI covered?", plan_id=HERO_PLAN)
        theirs = retrieve.retrieve("Is a knee MRI covered?", plan_id=OTHER_PLAN)
        assert len(counted_search) == 2
        assert {r.chunk.plan_id for r in theirs} == {OTHER_PLAN}
        assert {r.chunk.plan_id for r in mine} == {HERO_PLAN}

    def test_a_rebuilt_index_is_searched_again(
        self, counted_search: list, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        retrieve.retrieve("Is a knee MRI covered?", plan_id=HERO_PLAN)
        monkeypatch.setattr(retrieve, "_index_stamp", lambda: 2.0)
        retrieve.retrieve("Is a knee MRI covered?", plan_id=HERO_PLAN)
        assert len(counted_search) == 2

    def test_a_callers_own_index_is_not_cached(self, counted_search: list) -> None:
        index = object()
        retrieve.retrieve("q?", plan_id=HERO_PLAN, bm25_index=index)  # type: ignore[arg-type]
        retrieve.retrieve("q?", plan_id=HERO_PLAN, bm25_index=index)  # type: ignore[arg-type]
        assert len(counted_search) == 2

    def test_the_cache_is_bounded(
        self, counted_search: list, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(retrieve, "RESULT_CACHE_SIZE", 3)
        for n in range(5):
            retrieve.retrieve(f"question {n}", plan_id=HERO_PLAN)
        assert len(retrieve._result_cache) == 3


class TestBm25Cache:
    def test_loaded_once_and_reloaded_after_a_rebuild(self, tmp_path: Path) -> None:
        path = tmp_path / "bm25.pkl"
        index_store.save_bm25([make_chunk("a", text="knee mri imaging")], path)
        first = index_store.cached_bm25(path)
        assert index_store.cached_bm25(path) is first

        index_store.save_bm25([make_chunk("b", text="deductible")], path)
        stamp = path.stat().st_mtime + 5
        os.utime(path, (stamp, stamp))
        rebuilt = index_store.cached_bm25(path)
        assert rebuilt is not first
        assert rebuilt.chunk_ids == ["b"]
        index_store.clear_search_caches()

    def test_a_missing_index_still_says_how_to_build_it(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError, match="build-index"):
            index_store.cached_bm25(tmp_path / "missing.pkl")


class TestRerankerEngine:
    def test_an_unknown_engine_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.ai import reranker
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "reranker_backend", "gpu-magic")
        with pytest.raises(ValueError, match="RERANKER_BACKEND"):
            reranker.reranker_backend()

    @pytest.mark.parametrize("architecture", ["bert", "xlm-roberta"])
    def test_onnx_scores_match_pytorch(self, tmp_path: Path, architecture: str) -> None:
        pytest.importorskip("onnx")
        pytest.importorskip("onnxruntime")
        pytest.importorskip("sentence_transformers")
        import numpy as np
        from sentence_transformers import CrossEncoder
        from transformers import (
            BertConfig,
            BertForSequenceClassification,
            BertTokenizerFast,
            XLMRobertaConfig,
            XLMRobertaForSequenceClassification,
        )

        from app.ai.reranker import OnnxCrossEncoder, export_onnx

        specials = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]
        words = specials + sorted(
            {"is", "a", "knee", "mri", "covered", "what", "my", "plan", "cost", "imaging"}
        )
        (tmp_path / "vocab.txt").write_text("\n".join(words), encoding="utf-8")
        tokenizer = BertTokenizerFast(vocab_file=str(tmp_path / "vocab.txt"))
        tokenizer.model_max_length = 512
        tokenizer.save_pretrained(tmp_path)
        shape = {
            "vocab_size": len(words), "hidden_size": 32, "num_hidden_layers": 2,
            "num_attention_heads": 2, "intermediate_size": 64, "num_labels": 1,
        }  # fmt: skip
        if architecture == "bert":
            model = BertForSequenceClassification(BertConfig(**shape))
        else:
            config = XLMRobertaConfig(**shape, type_vocab_size=2, pad_token_id=0)
            model = XLMRobertaForSequenceClassification(config)
        model.save_pretrained(tmp_path)

        export_onnx(str(tmp_path), tmp_path / "model.onnx")
        pairs = [("is a knee mri covered", "what my plan cost " * n) for n in range(1, 25)]
        expected = np.asarray(
            CrossEncoder(str(tmp_path)).predict(pairs, batch_size=16, show_progress_bar=False)
        )
        got = OnnxCrossEncoder(str(tmp_path), tmp_path / "model.onnx").predict(pairs)
        assert np.abs(expected - got).max() < 1e-4

    def test_the_int8_engine_builds_and_scores_in_range(self, tmp_path: Path) -> None:
        """The 8-bit copy is made once and gives 0-1 scores; accuracy is eval-retrieval's job."""
        pytest.importorskip("onnx")
        pytest.importorskip("onnxruntime")
        from transformers import BertConfig, BertForSequenceClassification, BertTokenizerFast

        from app.ai.reranker import OnnxCrossEncoder, export_onnx, quantized_path

        words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "knee", "mri", "plan"]
        (tmp_path / "vocab.txt").write_text("\n".join(words), encoding="utf-8")
        BertTokenizerFast(vocab_file=str(tmp_path / "vocab.txt")).save_pretrained(tmp_path)
        config = BertConfig(
            vocab_size=len(words), hidden_size=32, num_hidden_layers=1,
            num_attention_heads=2, intermediate_size=64, num_labels=1,
        )  # fmt: skip
        BertForSequenceClassification(config).save_pretrained(tmp_path)
        export_onnx(str(tmp_path), tmp_path / "model.onnx")

        quantized = quantized_path(tmp_path / "model.onnx")
        assert quantized.name == "model.int8pc.onnx"
        assert quantized_path(tmp_path / "model.onnx") == quantized  # reused, not rebuilt
        scores = OnnxCrossEncoder(str(tmp_path), quantized).predict([("knee mri", "plan")] * 3)
        assert ((scores >= 0) & (scores <= 1)).all()

    def test_openvino_cpu_scores_match_pytorch(self, tmp_path: Path) -> None:
        """OpenVINO reads the same export; on the CPU its scores match PyTorch's."""
        pytest.importorskip("onnx")
        pytest.importorskip("openvino")
        import numpy as np
        from sentence_transformers import CrossEncoder
        from transformers import BertConfig, BertForSequenceClassification, BertTokenizerFast

        from app.ai.reranker import OpenVinoCrossEncoder, export_onnx

        words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "knee", "mri", "plan", "cost"]
        (tmp_path / "vocab.txt").write_text("\n".join(words), encoding="utf-8")
        tokenizer = BertTokenizerFast(vocab_file=str(tmp_path / "vocab.txt"))
        tokenizer.model_max_length = 512
        tokenizer.save_pretrained(tmp_path)
        config = BertConfig(
            vocab_size=len(words), hidden_size=32, num_hidden_layers=2,
            num_attention_heads=2, intermediate_size=64, num_labels=1,
        )  # fmt: skip
        BertForSequenceClassification(config).save_pretrained(tmp_path)
        export_onnx(str(tmp_path), tmp_path / "model.onnx")

        pairs = [("knee mri", "plan cost " * n) for n in range(1, 15)]
        expected = np.asarray(
            CrossEncoder(str(tmp_path)).predict(pairs, batch_size=4, show_progress_bar=False)
        )
        got = OpenVinoCrossEncoder(str(tmp_path), tmp_path / "model.onnx").predict(pairs)
        assert np.abs(expected - got).max() < 1e-4
        assert os.environ.get("OPENVINO_TELEMETRY_OPTOUT") == "1"

    def test_a_missing_openvino_device_is_reported(self, tmp_path: Path) -> None:
        pytest.importorskip("openvino")
        from app.ai.reranker import OpenVinoCrossEncoder

        with pytest.raises(RuntimeError, match="NO_SUCH_DEVICE"):
            OpenVinoCrossEncoder("unused", tmp_path / "x.onnx", device="NO_SUCH_DEVICE")
