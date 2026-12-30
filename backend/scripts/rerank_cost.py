"""Search speed against retrieval quality for one reranker setting (measurement only)."""

import os
import statistics
import time

import yaml

from app.ai import reranker
from app.config import get_settings
from app.rag import retrieve
from app.rag.answer import search
from scripts.eval_retrieval import plan_for
from scripts.retrieval_diagnostics import PARAPHRASES, PROBES, TESTSET, _key

retrieve.RERANK_CANDIDATES = int(os.environ["CANDIDATES"])
tokens = int(os.environ["TOKENS"])
get_settings().reranker_backend = os.environ["ENGINE"]
scorer = reranker.get_reranker()
scorer.max_length = tokens
if hasattr(scorer, "tokenizer"):
    scorer.tokenizer.model_max_length = tokens

items = {str(i["id"]): i for i in yaml.safe_load(TESTSET.read_text(encoding="utf-8"))}


def expected(item):
    return [_key(str(s["doc_id"]), int(s["page"])) for s in item.get("expected_sources") or []]


asked = [
    (k, "test", str(i["turns"][0]), expected(i), i["user"])
    for k, i in items.items()
    if i.get("expected_sources") and i["expect"] == "answer"
]
asked += [(k, "reword", t, expected(items[k]), items[k]["user"]) for k, t in PARAPHRASES]
asked += [(k, "probe", t, list(e or ()), "M10234") for k, t, e in PROBES]
plans = {}
ranks, times, refused, missed = {}, [], [], []
search("warm up the models", plan_id=None)
for key, kind, text, want, user in asked:
    plan = plans.setdefault(user, None) or plans.update({user: plan_for(user)}) or plans[user]
    started = time.perf_counter()
    found = search(text, plan_id=plan)
    times.append(time.perf_counter() - started)
    got = [_key(r.chunk.doc_id, r.chunk.page) for r in found.results]
    if not want:
        refused.append(not found.answerable)
        continue
    rank = next((i for i, k in enumerate(got, 1) if k in want), 0)
    ranks.setdefault(kind, []).append(rank)
    if not rank or not found.answerable:
        missed.append(f"{key}:{kind}:rank{rank}:{'ok' if found.answerable else 'refused'}")
flat = [r for v in ranks.values() for r in v]
times.sort()
print(
    "COST", os.environ["ENGINE"], "cand", os.environ["CANDIDATES"], "tok", tokens,
    "hit1", sum(r == 1 for r in flat), "hit5", sum(r > 0 for r in flat), "of", len(flat),
    {k: f"{sum(r > 0 for r in v)}/{len(v)}" for k, v in ranks.items()},
    "refused", f"{sum(refused)}/{len(refused)}",
    "p50", round(statistics.median(times), 2), "p90", round(times[int(0.9 * len(times))], 2),
)  # fmt: skip
print("COSTMISS", missed)
