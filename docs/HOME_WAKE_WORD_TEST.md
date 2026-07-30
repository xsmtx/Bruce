# "Hey Bruce" wake word — home test checklist

Custom-trained model deployed at `data/models/hey_bruce.onnx`, wired in via
`voice.wake_word_model_path` in `config/default.yaml`. Trained metrics from
the run itself: accuracy 0.742, recall 0.489, false positives/hr 0.44 (see
`docs/wake_word_training.md` for the training recipe). These are synthetic
(TTS-only) training numbers — real-microphone behavior is what actually
matters and can only be checked by a human speaking into the mic, which is
why this is a manual checklist rather than something already verified.

Run from `E:\Bruce`:
```
.venv\Scripts\python.exe scripts\voice_smoke_test.py
```

## Checklist

- [ ] **Basic trigger** — say "Hey Bruce" in a normal voice, quiet room.
      Does it wake up reliably? Try it 5-10 times.
- [ ] **Distance/volume** — same test from across the room, and quietly.
      Does it still catch it, or only up close?
- [ ] **Background noise** — TV/music on, or normal room noise. Does it
      still trigger on "Hey Bruce," and does the noise itself cause false
      triggers?
- [ ] **False positives** — talk normally for a few minutes *without* saying
      "Hey Bruce" (including words that sound similar). Does it ever
      trigger when it shouldn't?
- [ ] **Full pipeline** — after it wakes up, does it actually listen,
      transcribe, respond, and speak correctly (not just detect the wake
      word)?

## If it's not working well

- **Doesn't trigger enough (misses "Hey Bruce")** → lower
  `voice.wake_word_threshold` in `config/default.yaml` (currently `0.5`,
  try `0.4` or `0.35`).
- **Triggers too often on other sounds/words** → raise the threshold instead
  (`0.6`+).
- **Still bad either way after threshold tuning** → the model likely needs
  retraining with more samples/epochs — report back what specifically went
  wrong (too many misses vs. too many false positives) and we'll adjust the
  training config.

Report results back and we'll tune from there.
