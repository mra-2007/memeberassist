# Benchmark evidence

Raw console output from Ali's laptop (20 CPU cores, Intel Arc integrated graphics), 12 Dec 2026,
kept as evidence for the speed work in PR #15. Converted from PowerShell's UTF-16 output to UTF-8;
otherwise unchanged. All member and claim ids in these files are synthetic demo data.

| File | Command | Shows |
| --- | --- | --- |
| `rerank_bench.txt` | `uv run python -m scripts.bench_reranker --speed-questions 4` | Reranker hit rate and seconds per question for torch, onnx, onnx-int8, openvino-cpu and openvino-gpu (21 pinned questions). openvino-gpu: 20/21 at 1.07 s median vs torch 20/21 at 10.10 s. |
| `speed_results.txt` | `uv run python -m scripts.measure_latency --rounds 2`, before and after | End-to-end latency per stage on the demo questions, before and after the speed changes. Some rows show `llm_unavailable` where a free-tier quota ran out during the run. |

Latency here was measured with free-tier model quotas, so answer-model times vary with provider load.
