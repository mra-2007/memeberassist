"""Phase 14 done-check: 5 spoken test questions transcribed and answered.

Reads ``eval/voice/questions.yaml``. For each question it takes the recording
``eval/voice/audio/<id>.wav`` (made with ``--make-audio`` from the operating
system's own text-to-speech, or recorded by hand), transcribes it with the
local faster-whisper model, scores the transcript against the question (word
error rate), and then, unless ``--no-answer``, signs in as the demo member and
sends the transcript through ``/api/chat`` exactly as the browser would, so the
answer passes every SecureGateway layer and the real language model.

Run: ``uv run python manage.py voice-check --make-audio``
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import yaml

from app.ai import stt
from app.config import get_settings

VOICE_DIR = Path(__file__).resolve().parents[2] / "eval" / "voice"
AUDIO_DIR = VOICE_DIR / "audio"
MAX_WER = 0.2


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("-", " "))


def word_error_rate(reference: str, heard: str) -> float:
    """Word-level edit distance divided by the reference length."""
    ref, hyp = _words(reference), _words(heard)
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[-1] / max(len(ref), 1)


def _speak(text: str, out: Path) -> None:
    """Write ``text`` as speech to ``out`` (WAV) with the OS text-to-speech."""
    system = platform.system()
    if system == "Windows":
        quoted = text.replace("'", "''")
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.SetOutputToWaveFile('{out}'); $s.Speak('{quoted}'); $s.Dispose()"
        )
        cmd = ["powershell", "-NoProfile", "-Command", script]
    elif system == "Darwin":
        cmd = ["say", "-o", str(out), "--data-format=LEI16@16000", text]
    else:
        engine = shutil.which("espeak-ng") or shutil.which("espeak")
        if engine is None:
            raise SystemExit("No text-to-speech found: install espeak-ng, or record the files.")
        cmd = [engine, "-w", str(out), text]
    subprocess.run(cmd, check=True, capture_output=True)


def _answer(client: Any, text: str) -> dict[str, Any]:
    response = client.post(
        "/api/chat",
        json={"message": text},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    response.raise_for_status()
    blocks = [
        json.loads(b.split("data: ", 1)[1]) for b in response.text.split("\n\n") if "data: " in b
    ]
    return blocks[-1] if blocks else {}


def _login(username: str) -> Any:
    from fastapi.testclient import TestClient

    from app.main import create_app

    password = get_settings().demo_password
    if not password:
        raise SystemExit("DEMO_PASSWORD is not set in .env; use --no-answer or set it.")
    client = TestClient(create_app())
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    if response.status_code != 200:
        raise SystemExit(f"Login as {username} failed: {response.status_code} {response.text}")
    return client


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--make-audio", action="store_true", help="Speak missing files with OS TTS."
    )
    parser.add_argument("--no-answer", action="store_true", help="Only transcribe.")
    parser.add_argument("--user", default="M10234", help="Demo member to ask as.")
    args = parser.parse_args()

    questions = yaml.safe_load((VOICE_DIR / "questions.yaml").read_text(encoding="utf-8"))
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    client = None if args.no_answer else _login(args.user)

    failures = 0
    for q in questions:
        audio_path = AUDIO_DIR / f"{q['id']}.wav"
        if not audio_path.exists():
            if not args.make_audio:
                raise SystemExit(f"Missing {audio_path}; run with --make-audio or record it.")
            _speak(q["text"], audio_path)
        result = stt.transcribe(audio_path.read_bytes())
        wer = word_error_rate(q["text"], result.text)
        ok = wer <= MAX_WER
        line = (
            f"{q['id']}  WER {wer:.2f}  {result.duration_seconds:>4.1f}s audio  "
            f"{result.transcribe_ms:>5} ms  heard: {result.text!r}"
        )
        if client is not None:
            if q is not questions[0]:
                time.sleep(4)  # stay under free-tier LLM rate limits
            done = _answer(client, result.text)
            path = done.get("path", "?")
            # Only a real answer counts; "not_found" means the bot could not answer.
            ok = ok and path == "answered" and bool(done.get("reply"))
            line += f"\n     path {path}  reply: {str(done.get('reply', ''))[:140]!r}"
            if path == "not_found":
                line += "\n     (no answer found: is the search index built? manage.py build-index)"
        print(("PASS " if ok else "FAIL ") + line, flush=True)
        failures += not ok

    print(f"\n{len(questions) - failures}/{len(questions)} passed ({stt.status()['name']})")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
