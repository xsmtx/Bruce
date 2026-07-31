# Bruce

A local-first AI companion for Windows 11. Everything — the LLM, memory, and
embeddings — runs on your machine; the network is never required for normal
use.

Phases 1 (text-first core) and 2a (voice pipeline) are done. See
[docs/ROADMAP.md](docs/ROADMAP.md) for what's coming (computer control,
vision, multi-agent orchestration, MCP, RAG, the cinematic 3D avatar UI,
workflow-learning Skills, containerized deployment) and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the pieces fit together.

## Prerequisites

- Windows 11
- [Ollama](https://ollama.com) installed and running
- Python 3.11 (a separate interpreter from any other Python you have — most
  of the local-AI ecosystem doesn't support the newest Python yet)

Pull the models Bruce needs once:

```powershell
ollama pull qwen2.5-coder:14b # or any chat model you prefer — see config/default.yaml
ollama pull nomic-embed-text  # powers local semantic memory search
```

## Setup

```powershell
.\scripts\setup_env.ps1
```

This creates `.venv` (Python 3.11) and installs Bruce in editable mode.

## Run

```powershell
.venv\Scripts\Activate.ps1
uvicorn bruce.main:app --reload --port 8420
```

Open http://localhost:8420 in a browser.

## Voice (Phase 2a)

Voice is off by default (mic access is opt-in). One-time setup:

```powershell
.venv\Scripts\Activate.ps1
python scripts/download_voice_models.py
```

This downloads the wake-word/VAD models (via openWakeWord) and Piper's
English + Turkish voices — all local afterward, no runtime network use. Then
either set `voice.enabled: true` in `config/default.yaml` and restart, or
click the voice pill in the web UI (top right) / `POST /api/voice/enable` to
turn it on live without restarting.

Say "hey jarvis" (the pretrained placeholder wake word — see
[docs/wake_word_training.md](docs/wake_word_training.md) for training a
real "Hey Bruce" model), then speak. Interrupt Bruce mid-reply to test
barge-in.

To debug the voice pipeline in isolation (no server, no LLM):
```powershell
python scripts/voice_smoke_test.py
```

## Configuration

All runtime behavior is controlled by [`config/default.yaml`](config/default.yaml).
Override any value with an environment variable (or `.env`, see `.env.example`)
using the `BRUCE_` prefix and `__` for nesting, e.g.:

```
BRUCE_LLM__PROVIDER=openai_compatible
BRUCE_LLM__BASE_URL=http://localhost:1234/v1   # LM Studio
BRUCE_LLM__MODEL=qwen2.5-7b-instruct
```

## Remote access (phone/tablet/other machines)

By default Bruce binds to `127.0.0.1` and every route is open — safe only
because nothing outside the machine can reach it. To reach Bruce from another
device on your network, you need both a bound network interface **and** an
API token, since opening the port without a token would expose everything
(chat, memory, running shell-command skills, ...) to anyone on the network:

```
BRUCE_SERVER__HOST=0.0.0.0
BRUCE_SERVER__API_TOKEN=<a long random secret>
```

then run with the dedicated entrypoint (not the raw `uvicorn --reload` dev
command above):

```powershell
bruce-serve
```

On first load from another device, the web UI will prompt for the token and
store it locally. `bruce-serve` refuses to start if `BRUCE_SERVER__HOST` is
non-loopback and no `BRUCE_SERVER__API_TOKEN` is set.

**Caveat**: this guard only applies to `bruce-serve`. Manually passing
`uvicorn bruce.main:app --host 0.0.0.0` bypasses it entirely (the app has no
way to see that flag) — always use `bruce-serve` for remote access.

Switching between Ollama, LM Studio, vLLM, or any other OpenAI-compatible
backend is a config change — never a code change.

## Testing

```powershell
pytest
ruff check .
```

Tests never require a live Ollama instance, network access, a microphone, or
speakers — LLM calls, embeddings, and voice hardware/models are all stubbed.

## Project layout

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
