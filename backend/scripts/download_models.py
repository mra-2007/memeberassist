"""Download and verify the local AI models required by MemberAssist."""

from app.ai import nli, stt
from app.ai.embeddings import get_embedder
from app.ai.reranker import get_reranker
from app.ai.signals import status, warm_up


def main() -> None:
    print("Loading embedding model...", flush=True)
    get_embedder()
    print("PASS: Embedding model", flush=True)

    print("Loading reranker model...", flush=True)
    get_reranker()
    print("PASS: Reranker model", flush=True)

    print("Loading speech-to-text model...", flush=True)
    try:
        stt.load()
        print(f"PASS: {stt.status()['name']}", flush=True)
    except stt.SttUnavailableError as error:
        # Voice input is optional (uv sync --extra voice); the app runs without it.
        print(f"SKIP: speech-to-text: {error}", flush=True)

    print("Loading proof-mode NLI model...", flush=True)
    nli.warm_up()
    proof = nli.status()
    print(f"{'PASS' if proof['state'] == 'ready' else 'SKIP'}: {proof['name']} {proof['detail']}")

    print("Loading security classifiers...", flush=True)
    warm_up()

    classifiers = status()
    failed = []

    for model in classifiers:
        name = model["name"]
        if model["state"] == "ready":
            print(f"PASS: {name}", flush=True)
        else:
            failed.append(name)
            print(f"FAIL: {name}: {model['detail']}", flush=True)

    if failed or len(classifiers) != 2:
        raise SystemExit("Required security models are unavailable.")

    print("SUCCESS: All required local AI models are ready.", flush=True)


if __name__ == "__main__":
    main()
