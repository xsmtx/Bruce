"""One-time setup: downloads the local models the voice pipeline needs.

Same category as `ollama pull` — necessary one-time network use, never used
at runtime. Safe to re-run; skips whatever is already present. Run inside
the project venv (`.venv\\Scripts\\Activate.ps1`) so `bruce` is importable.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from bruce.core.config import get_settings


def main() -> None:
    settings = get_settings()
    voice = settings.voice

    settings.resolve_path("data/models").mkdir(parents=True, exist_ok=True)
    settings.resolve_path("data/voices").mkdir(parents=True, exist_ok=True)

    print("Downloading openWakeWord models (wake word + melspectrogram/embedding + Silero VAD)...")
    import openwakeword
    from openwakeword.utils import download_models

    download_models(model_names=["hey_jarvis_v0.1"])

    # Copy Silero VAD's onnx into our own project-relative data/ dir — a
    # stable path, not tied to venv/site-packages internals.
    src_vad = Path(openwakeword.VAD_MODELS["silero_vad"]["model_path"])
    dest_vad = settings.resolve_path(voice.vad_model_path)
    if not dest_vad.exists():
        shutil.copyfile(src_vad, dest_vad)
        print(f"  copied Silero VAD model to {dest_vad}")
    else:
        print(f"  Silero VAD model already present at {dest_vad}")

    print("Downloading Piper voices...")
    from piper.download_voices import download_voice

    for lang, rel_path in voice.tts_voices.items():
        dest = settings.resolve_path(rel_path)
        voice_name = dest.stem  # e.g. "en_US-amy-medium"
        if dest.exists():
            print(f"  {lang}: {voice_name} already present")
            continue
        print(f"  {lang}: downloading {voice_name}...")
        download_voice(voice_name, dest.parent)

    print(
        "\nDone. Set voice.enabled: true in config/default.yaml "
        "(or POST /api/voice/enable) to turn it on."
    )


if __name__ == "__main__":
    main()
