# Training a custom "Hey Bruce" wake word (Phase 2b)

Not implemented yet — this is the concrete recipe for when it happens. The
voice pipeline already supports it with zero code changes: point
`voice.wake_word_model_path` at the resulting `.onnx` file (see
`voice/wake_word.py` / `voice/factory.py::resolve_wake_word_model` — any
value containing a path separator is treated as a custom model file rather
than a pretrained name).

## Why this is a separate phase

openWakeWord's training pipeline is a real, working, but heavyweight and
somewhat separate piece of engineering from the rest of the voice pipeline:

- It needs **TensorFlow** (training happens in TF, then exports to ONNX for
  inference) — a large, separate dependency from the onnxruntime-only
  inference stack the rest of Phase 2a uses.
- It needs multi-gigabyte **one-time downloads**: openWakeWord's
  pre-featurized negative-audio dataset (so you don't have to record hours of
  "not the wake word" audio yourself) and a room-impulse-response/noise
  augmentation set (for robustness to real-room acoustics).
- Wake-word accuracy can only be judged by a human actually saying the phrase
  to a real microphone — nothing about it can be verified by an automated
  test or by an agent without microphone access.

None of that blocks the rest of the voice pipeline, which already works
today with the pretrained `hey_jarvis` model as a swappable placeholder.

## The recipe

1. **Set up a training environment.** Keep this separate from `.venv` (the
   runtime env) — TensorFlow is only needed for training, never at runtime.
   ```powershell
   py -3.11 -m venv .venv-train
   .venv-train\Scripts\Activate.ps1
   pip install openwakeword tensorflow piper-tts
   ```

2. **Generate synthetic positive samples.** Use several different Piper
   voices (already a Phase 2a dependency) to say "Hey Bruce" with varied
   phrasing/emphasis, then apply openWakeWord's augmentation utilities
   (pitch/speed jitter, background noise, room impulse response) to each
   clip. openWakeWord's `automatic_model_training.ipynb` notebook
   (in the [openWakeWord repo](https://github.com/dscripka/openWakeWord))
   documents this exact step — follow it with the target phrase set to
   "hey bruce" and Piper as the TTS engine. Aim for at least a few thousand
   augmented positive clips; more voices and more augmentation variety matter
   more than raw clip count.

3. **Get the negative dataset.** Follow the same notebook's instructions to
   download openWakeWord's pre-computed negative feature set — this avoids
   needing to record or source your own "definitely not the wake word" audio.

4. **Train.** Run the notebook's training step against the positive clips +
   negative features. This trains a small classifier on top of openWakeWord's
   frozen audio-embedding model — fast (the embedding model is frozen; only a
   small head is trained), typically minutes to low hours on a CPU, faster on
   GPU.

5. **Export to ONNX and validate.** The notebook exports both `.tflite` and
   `.onnx`; we only need the `.onnx` file. Test it standalone before wiring
   it in:
   ```powershell
   python -c "from openwakeword.model import Model; m = Model(wakeword_models=['path/to/hey_bruce.onnx'], inference_framework='onnx'); print(m.predict(__import__('numpy').zeros(1280, dtype='int16')))"
   ```

6. **Wire it in.** Copy the `.onnx` file into `data/models/`, then either:
   - Edit `config/default.yaml`: `voice.wake_word_model_path: data/models/hey_bruce.onnx`, or
   - Set the env var: `BRUCE_VOICE__WAKE_WORD_MODEL_PATH=data/models/hey_bruce.onnx`

   Restart the server (or `POST /api/voice/disable` then `/api/voice/enable`
   to reload live). No other code changes needed — `WakeWordDetector` and
   `VoiceLoop` are already model-path-driven.

7. **Tune the threshold.** `voice.wake_word_threshold` (default `0.5`) trades
   off false triggers vs missed wake-ups. Custom models, especially early
   ones, often need a different threshold than the pretrained `hey_jarvis`
   model — adjust based on real testing with `scripts/voice_smoke_test.py`.

## A note on scope

This document describes training *one* wake word. If a second wake word
("Computer", per the original spec) is ever wanted too, openWakeWord
supports loading multiple `wakeword_models` simultaneously — `WakeWordDetector`
would need a small extension to track multiple model keys instead of one
(currently `self._model_key = next(iter(self._model.models.keys()))` assumes
a single model). Not needed until there's an actual second trained model to
wire up.
