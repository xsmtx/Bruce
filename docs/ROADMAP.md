# Roadmap

Phase 1 (this codebase today) is the architectural skeleton: FastAPI backend,
pluggable local-LLM providers, real long-term memory, a plugin/tool system,
and a minimal chat UI. Every phase below extends this skeleton — none of them
require re-architecting it.

## Phase 2 — Voice pipeline

**Phase 2a (done):** OpenWakeWord → Silero VAD → faster-whisper (Turkish +
English, GPU) for input; streaming, sentence-chunked Piper TTS for output.
Barge-in with a concurrent monitor, basic NLMS echo cancellation, hand-rolled
noise suppression and AGC. A full state machine (`voice/pipeline.py`) reusing
the existing `ConversationManager` unchanged. Live enable/disable via
`POST /api/voice/enable|disable` (no restart), with a status pill in the web
UI. See ARCHITECTURE.md's "Voice pipeline" section for the backend choices
and why, all verified against this machine rather than assumed.

**Phase 2b (done):** custom "Hey Bruce" wake-word model trained per
[wake_word_training.md](wake_word_training.md)'s recipe (synthetic sample
generation via Piper, openWakeWord's negative/RIR datasets), deployed at
`data/models/hey_bruce.onnx` and wired in via `voice.wake_word_model_path`
in `config/default.yaml` (training metrics: accuracy 0.742, recall 0.489,
false positives/hr 0.44 — synthetic/TTS-only numbers, real-microphone
behavior is what actually matters). Verified live against a real
microphone using [HOME_WAKE_WORD_TEST.md](HOME_WAKE_WORD_TEST.md)'s
checklist (basic trigger, distance/volume, background noise, false
positives, full pipeline) — works reliably, no threshold retuning needed.

**Also still open from the original voice spec, pushed to later phases**:
resuming an interrupted explanation after handling a barge-in (currently
every interruption becomes the new turn — real and complete on its own, but
not "remembers where it left off"). Plugin process-level isolation/
sandboxing (voice control raises the stakes of a misbehaving plugin) is
**done** — see Phase 3 below and ARCHITECTURE.md's "Plugin sandboxing"
section.

## Phase 3 — Computer control & developer tooling

**Slice 1 (done): the safety foundation.** A real confirmation framework
(`automation/`) — every tool declares a `SafetyLevel`; `MEDIUM`+ never
executes from a tool call, it becomes a `PendingAction` that only a direct
human action (a UI button click, or a keyword-matched voice yes/no — never
the LLM's own judgment) can approve or deny. File operations
(`file_ops_plugin.py`: list/read/search read-only, create low-risk,
move/rename/delete gated) and terminal execution (`terminal_plugin.py`:
PowerShell/CMD/WSL, always `HIGH`, no heuristic bypass — every command is
confirmed). See ARCHITECTURE.md's "Confirmation framework" section.

**Slice 2 (done):** desktop control — window management (`desktop_plugin.py`:
list/focus/move/resize/minimize/maximize/restore, `close_window` gated
`MEDIUM` through the same confirmation framework as `delete_file`),
volume/brightness (`pycaw`/`screen_brightness_control` — the latter chosen
over raw WMI after WMI failed live on this machine's external monitors),
clipboard, toast notifications, launching apps. Screenshots/OCR
(`screen_plugin.py`, kept separate — see ARCHITECTURE.md) return extracted
text directly since Bruce has no vision-capable LLM wired in yet; that's
Phase 4.

**Slice 3 (done):** repository inspection (`repo_plugin.py`) — static
language/framework/tooling detection (Python, JS/TS + React/Next.js/Vue/
NestJS/Express, Go, Rust, C#/.NET, Ruby, PHP + Laravel, Docker, Terraform,
Kubernetes via content-sniffing, Nginx/Apache, GitHub Actions/GitLab CI),
plus four dedicated `READ_ONLY` Git query tools (`git_status`, `git_log`,
`git_diff`, `git_branch`) — each runs one fixed `git` argv, so unlike
`run_shell_command` they can't be used to smuggle a mutating command through
an unconfirmed path. Mutating Git/Docker operations still go through
`run_shell_command` (always `HIGH`, always confirmed) — this slice
deliberately added no new tools for those. See ARCHITECTURE.md's "Repository
inspection" section.

**Plugin process-level sandboxing (done):** Windows Job Object confinement
(`plugins/sandbox.py`) for subprocess-spawning plugins (`terminal_plugin`,
`repo_plugin`'s git calls, `system_info_plugin`'s `nvidia-smi` call) — whole
process-tree kill on timeout (not just the direct child), UI restrictions
(no clipboard/system-parameter/shutdown access from the confined tree). See
ARCHITECTURE.md's "Plugin sandboxing" section for what's covered, the
deliberate desktop/screen scope boundary, and a real bug
(`JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK`) the test suite caught during
implementation. Phase 3's scope is now fully complete.

## Phase 4 — Vision agent (done)
Periodic, budget-aware desktop screenshots (`vision/pipeline.py`'s
`VisionLoop`, opt-in via `vision.enabled`, off by default) — see
ARCHITECTURE.md's "Vision agent" section for the three-gate design (screen-
change detection, an OCR error-keyword gate, and notification rate
limiting) and a real finding from live testing: the small vision model this
project uses (`moondream:1.8b`, chosen for its footprint alongside the
existing text model) turned out unreliable for judging "is there a
problem" directly, so OCR does that detection deterministically and the
vision model only summarizes. IDE/terminal/browser/dialog detection via
`win32gui` title/class matching; proactive observations surface as a
Windows toast, rate-limited so a persistent unfixed error doesn't
retrigger every capture interval, never interrupting via voice/chat.

**Known gap, accepted for now**: purely visual problems with no on-screen
text (crash-dialog icons, a chart that looks wrong) aren't covered — the
OCR gate only catches text-based errors (stack traces, exceptions,
compiler errors). Full "chart/GUI understanding" would need a larger
vision model than proved reliable here; revisit if one is adopted later.

## Phase 5 — Multi-agent system + MCP + local RAG

**Slice 1 (done): bounded multi-step tool chaining.** `ConversationManager.stream_reply`
(`ai/conversation.py`) now loops up to `_MAX_TOOL_CHAIN_ROUNDS` (5) rounds —
the model can call a tool, see its result, and decide to call another based
on it, within one turn, instead of the old strict single round. Verified
live against the real model (qwen2.5-coder:14b): asked to "list files in
docs/, then read whichever is the architecture doc," it correctly called
`list_directory` first, read the result, and only then called `read_file`
with the specific filename it found — a genuinely sequential dependency the
old single-round code could never produce. Chaining stops automatically
(no further rounds) the instant a round contains a tool call needing human
confirmation — same as a single-round turn always did — with no mechanism
to resume the chain after later approval; a user continuing afterward is
treated as a fresh turn, the same non-goal `voice/pipeline.py` already
established for resuming after a barge-in. See ARCHITECTURE.md's
"Conversation orchestration" section.

**Slice 2 (done): local hybrid RAG.** `search/` — a background `FileIndexLoop`
(opt-in via `search.enabled`, off by default) incrementally indexes
`search.watched_paths` into a second ChromaDB collection (semantic) and a
dedicated FTS5 SQLite index (keyword), covering text/code, PDFs, and Office
documents (`.docx`/`.xlsx`/`.pptx`). Periodic mtime/hash-based incremental
scanning stands in for real file-watching (same tick model as
`VisionLoop`), so unchanged files cost nothing and merely-touched files skip
re-embedding. Query side fuses both result lists via Reciprocal Rank Fusion
and is exposed as the `search_files` tool. See ARCHITECTURE.md's "Local
hybrid RAG" section for the full design.

**Slice 3 (done): MCP client support.** `mcp/` connects to external MCP
servers, local (stdio) or remote (streamable HTTP), and exposes their
tools through the same `ToolSpec`/confirmation machinery every plugin
uses (`mcp__server__tool` naming). Servers are managed dynamically via
`POST/DELETE /api/mcp/servers` — add/remove/enable/disable/change a
server's trust level at runtime, no restart — with `config/default.yaml`'s
`mcp.servers` only seeding initial rows into the database, not the
ongoing source of truth. Every MCP tool's safety level is a per-server,
human-set trust decision (`default_safety_level`, HIGH unless explicitly
lowered), never derived from the server's own self-reported tool
annotations, per the MCP spec's own warning against trusting those for
execution decisions. See ARCHITECTURE.md's "MCP client support" section,
including a real anyio task-affinity bug found and fixed during
implementation (each connection now owns a dedicated background task for
its whole life, so connect-at-startup/disconnect-from-an-API-request
works safely). This completes Phase 5.

## Multi-agent Coordinator (built on top of Phase 5)

The remaining piece of Phase 5's original spec — real multi-agent
orchestration, Planner/Architect/Coder/Reviewer/DevOps/Security/Research/
Vision/Memory/Writer/Presentation/Meeting agents behind a Coordinator — is
big enough to be its own initiative rather than a fourth Phase 5 slice.

**Slice 1 (done): Planner + Coder + Reviewer.** Scoped down to 3 of the 12
originally-envisioned roles with the user — the classic dev loop, and the
most concrete starting point given Bruce is already a computer-control/
coding assistant. `agents/coordinator.py`'s `AgentCoordinator` silently
routes a turn (one cheap classifier call, fails safe to the normal
single-agent path on any error) into Planner (plain-text plan) → up to
`agents.max_review_rounds` rounds of Coder (reuses the exact same
`run_tool_loop`/confirmation-gating the single-agent path uses, extracted
into `ai/tool_loop.py` specifically for this reuse) → Reviewer
(PASS/FAIL) → a final synthesized reply, streamed through the same
`/api/chat` contract with zero route changes. Intermediate plan/review
output is visible live via `/ws/agent-events`, appended into the same chat
transcript as pending-action cards. Opt-in via `agents.enabled` (off by
default). See ARCHITECTURE.md's "Multi-agent Coordinator" section,
including two real behaviors an initial naive extraction of the tool loop
would have silently dropped (found and fixed during design review): the
"no wasted second LLM call" optimization, and correctly halting the
Reviewer loop immediately when a Coder round defers to a `PendingAction`
instead of risking a duplicate confirmation card.

**Slice 2 (done): Architect + DevOps + Writer + Security.** These 4 don't
map onto "one more fixed pipeline stage" each the way slice 1's roles did
— Architect is a pre-planning strategist, DevOps/Writer are *alternative*
executors (not additional stages), Security is a *conditional* reviewer —
so slice 2 extends the existing Planner/Coder/Reviewer stages rather than
bolting on 4 more always-on ones. Architect always runs first once
triggered (one more call, no tools, produces a short approach + a
`SECURITY_REVIEW: YES`/`NO` flag). Planner now also picks the executor via
a structured `EXECUTOR: coder|devops|writer` first line (same convention
as Reviewer's `PASS`/`FAIL`) — DevOps and Writer are different
system-prompt framings on the *same* execution loop Coder already used,
not a new mechanism. Security runs once, only after a Reviewer `PASS`, and
a Security `FAIL` surfaces as an explicit caveat in the final reply rather
than triggering another automatic revision round — a security concern
usually needs a human decision, not another autonomous attempt to fix it.
Live-verified end to end against the real model: Architect correctly
flagged a security-sensitive request, Reviewer passed the completed work,
Security correctly failed it (a fake API key written in plaintext), and
the final reply plainly surfaced the concern rather than hiding it. See
ARCHITECTURE.md's "Multi-agent Coordinator" section, including a design
review that caught a real control-flow gap before implementation (when
exactly Security should and shouldn't run, relative to the round loop's
`deferred`/round-cap exit paths) and a live-verification finding that
corrected an initial assumption about what `should_handle` would route.

**Slice 3 (done): Research.** A small, purely additive extension of
slice 2's "executor hat" mechanism — one more `EXECUTOR:` value and one
more `agents/coordinator.py` dispatch-dict entry, no new control-flow.
Only became a sensible addition once the web search/fetch/news plugins
(above) existed for it to actually use — Research nudges the executor
toward `web_search`/`fetch_url`/`get_news_headlines` for tasks needing
current information, and asks it to cite sources. Live-verified: a
research request correctly routed to `EXECUTOR: research`, made real
`web_search` calls, and produced a cited summary — with an honest caveat
also observed live: DuckDuckGo search results aren't curated, so citing a
source doesn't guarantee the source is reliable (unlike the news plugin's
user-chosen RSS feeds). See ARCHITECTURE.md's "Multi-agent Coordinator"
section.

**Slice 4 (done): Meeting.** The smallest addition of the four — no new
infrastructure needed at all, unlike Research. One more `EXECUTOR:` value
framed around turning a transcript/notes into a summary with decisions
and owner-attributed action items called out as a distinct list.
Live-verified: correctly read a real transcript file, correctly
identified the actual decision made, and correctly extracted both action
items with their correct owners and the dependency between them — a
clean result with no caveats. See ARCHITECTURE.md's "Multi-agent
Coordinator" section.

**Still open**: Presentation — Vision and Memory already exist as
separate systems (Phase 4's vision agent, the semantic-fact memory
store). Presentation needs a capability (document/slide generation) this
project doesn't have yet. Not started, scope and design not yet decided.

## Everyday-life assistant: web search, page fetch, and news (done)

Not part of the original written spec — the user asked for Bruce to help
outside of coding/system tasks too: reading important news on request, and
answering general questions with current information rather than only
what the base model knows from training. `plugins/builtin/web_plugin.py`
(`web_search` via `ddgs`/DuckDuckGo, `fetch_url` via `trafilatura`
extraction) and `plugins/builtin/news_plugin.py` (`get_news_headlines` via
`feedparser`, from user-configured RSS feeds — not general scraping or a
paid API) are Bruce's first plugins reaching the public internet. Opt-in
(`web.enabled`/`news.enabled`, off by default; `news.feed_urls` empty by
default). See ARCHITECTURE.md's "Web search, page fetch, and news"
section for the full design, including a real design-review finding: a
per-call "this is untrusted content" text prefix is a real but partial
mitigation, not a substitute for the pre-existing confirmation gate (which
still protects any destructive action regardless of this feature) — the
residual, accepted risk (a poisoned page steering an autonomous
`READ_ONLY → READ_ONLY` chained web call) is documented honestly rather
than assumed solved, with live results against the real model recorded
there.

## Phase 6 — Premium cinematic UI + real-time 3D avatar
React + TypeScript + Three.js/React Three Fiber. A stylized holographic
avatar (not photorealistic — avoids uncanny valley) with continuous idle
animation, phoneme-based lip-sync tied to streaming TTS, emotional/thinking/
listening/speaking/interruption states, dynamic camera, bloom/particle
post-processing. System panels: GPU/CPU/mic/speaker monitors, running agents,
background jobs, memory/skills/plugin viewers. Target 120fps, minimum 60fps,
rendering never blocking inference.

**Slice 1 (done): infrastructure.** `web/frontend/` is a Vite + React +
TypeScript + React Three Fiber app. `vite.config.ts` builds straight into
`web/static/` (`main.py`'s existing `StaticFiles` mount serves it — no
backend changes) and proxies `/api` (including the WebSocket routes) to
the FastAPI backend during `npm run dev`. All four features from the old
`app.js` were ported feature-for-feature, not redesigned yet: streaming
chat (`hooks/useChat.ts`, `AbortController`-cancellable, same
`bruce_session_id` localStorage key), the voice pill
(`hooks/useVoiceEvents.ts` + `components/VoicePill.tsx`), pending-action
confirmation cards (`hooks/useActionEvents.ts` +
`components/PendingActionCard.tsx`), and the multi-agent event cards
(`hooks/useAgentEvents.ts` + `components/AgentEventCard.tsx`). All four
interleave chronologically in one `timelineReducer.ts`-driven list,
matching the original single-`#chat`-container behavior. `components/
Scene.tsx` is a placeholder `<Canvas>` (wireframe icosahedron +
`OrbitControls`) proving the R3F rendering pipeline works — not the final
avatar, just this slice's proof and the slot the next slice replaces.
WebSocket hooks intentionally do **not** port the original's
module-level `let ws = null` connection guard — that pattern is wrong
under React's `<StrictMode>` double-invoke; each hook opens/closes its
own `WebSocket` inside a `useEffect` cleanup instead.

Live-verified against the real running backend (dev server + real
`uvicorn` process, browser automation, not just `tsc`/`vite build`
passing): chat streaming end-to-end, voice enable/disable with live
WS-driven pill state (idle/off), and the full pending-action flow —
asking Bruce to run a shell command produced a real `Confirmation
needed` card, clicking Approve executed it and rendered the real
`stdout`. No console errors during any of this. The production
`web/static/` build (built from this exact source, committed alongside
it) was verified to type-check and bundle cleanly.

Not yet done (future slices): the actual avatar, lip-sync, emotional
states, camera work, bloom/particles, and the system panels — this slice
is deliberately just the pipe the later work runs through.

**Slice 2 (done): avatar core + idle animation.** `components/
AvatarCore.tsx` replaces the placeholder wireframe icosahedron with the
first real avatar: an abstract, faceless "energy core" (a distorted
icosahedron via drei's `MeshDistortMaterial` for continuous organic
surface wobble, two independently-rotating semi-transparent rings, drei's
`Float` for idle bob/rotation) — chosen over a stylized humanoid bust
because there's no 3D-asset pipeline in this environment to build a
rigged/blend-shaped face, and a procedural face risks exactly the
uncanny-valley problem the design wants to avoid. The shape is deliberate
groundwork for later slices without needing a redesign: lip-sync becomes
audio-reactive `distort`/`speed` changes, emotional states become
color/speed/glow changes on the same object. No animation **state** prop
yet (no `idle | thinking | listening | speaking`) — this slice is only
the always-on idle loop; `OrbitControls.enableRotate` was turned off
since the core now owns all its own rotation. `.stage`'s height went from
`220px` to `300px` to give it room. Live-verified: idle motion confirmed
actually running (ring rotation and core shape changed between two
screenshots taken seconds apart, not just a static frame), no console
errors, production build renders identically through the real backend.

**Slice 3 (done): avatar state system.** `App.tsx`'s `deriveAvatarState()`
merges the two state signals that already existed — `useVoiceEvents`'s
`VoiceState` (authoritative when voice is enabled) and `useChat`'s
`sending` boolean (text-only mode's only signal: `thinking` while a
request is in flight, `idle` otherwise; text mode can never reach
`listening`/`speaking`) — and passes the result down through `Scene` to
`AvatarCore`. Colors are reused from the voice pill's existing per-state
palette (`index.css`), not invented — same state, same color everywhere,
which does mean the core's resting color changed from slice 2's blue to
green (matching the pill's idle color; blue is now `listening`). Core
color/emissive/point-light are lerped toward the target each frame
rather than snapped, avoiding a jarring pop; distort amount and rotation
speed change reactively with state. **Known, deliberate gap**: chat-
bubble errors don't turn the avatar red yet — only the voice-state/
`sending` signals are wired, not a separate transient error signal.
Live-verified: text-mode chat visibly turned the core orange while
streaming and settled back to green on completion; voice-mode idle state
matched the voice pill exactly; no console errors; production build
renders identically through the real backend.

**Slice 4 (done): Memory + Plugin side panels.** Before planning, checked
what the remaining "system panels" scope (GPU/CPU/mic/speaker monitors,
running agents, background jobs, memory/skills/plugin viewers) would
actually cost — the costs turned out wildly uneven: GPU/CPU needs new but
contained backend work (the `system_info` plugin only returns one
formatted string today, no structured route); mic-level meters need real
new DSP instrumentation (`voice/audio_io.py` computes no RMS/level at
all); a running-agents panel needs new persistent backend *state* (`core/
events.py`'s `EventBus` is pure fire-and-forget, no snapshot exists); a
skills viewer has nothing to show at all (Phase 7 is unbuilt). Memory
(`GET/DELETE /api/memory/facts`) and Plugins (`GET /api/plugins`) needed
zero new backend work, so this slice scoped to exactly those two.
`components/SidePanel.tsx` is a fixed-position overlay (doesn't resize
the existing centered chat column — not a layout redesign), toggled by a
new topbar button; `MemoryPanel.tsx` lists facts with a two-click
inline-confirm delete (no blocking native `confirm()`); `PluginsPanel.tsx`
is a read-only list. No live updates — facts added mid-conversation don't
appear until the panel is reopened/refreshed, a deliberate documented gap
rather than new WS plumbing. Live-verified against the real backend
(real plugin list, real facts, a real delete round-tripped to the
backend and back) with no console errors and an identical production
build. **Note**: verification accidentally deleted a real (non-test)
memory fact rather than a disposable one created for the test — caught
and disclosed immediately, and restored via the same code path the
memory classifier uses (new id, same content).

**Slice 5 (done): GPU/CPU/RAM monitor panel.** `system_info_plugin.py`
already collected this via `psutil`/`nvidia-smi`, but only as a
formatted string behind a rarely-called LLM tool — and its CPU
measurement (`psutil.cpu_percent(interval=0.3)`) blocks the event loop
for 300ms, fine once per LLM call but a real problem for something a
live panel would poll every few seconds. Refactored into structured
`collect_cpu_ram(interval)`/`collect_gpu()` collectors shared by the
existing tool (`interval=0.3`, accurate one-shot) and a new `GET
/api/system/status` route (`interval=None`, non-blocking) — one source
of truth, not duplicated logic. The route is gated on `system_info`
actually being loaded, matching the app's opt-in philosophy. Added
`tests/test_system_info_plugin.py`/`tests/test_api_system.py` — the
plugin had zero test coverage before this. `hooks/useSystemStatus.ts`
polls only while the side panel is open (3s interval, fully stops on
close); `components/SystemPanel.tsx` adds CPU/RAM/GPU bar meters as a
third `SidePanel` section. Live-verified on this RTX 5070 machine: real
non-zero GPU/CPU/RAM numbers over curl; the panel's numbers genuinely
changing between samples a few seconds apart, not frozen; polling
confirmed to stop firing (checked the backend access log) once the
panel closes; chat streaming and the avatar's state both kept working
normally while polling ran in the background — no stall.

**Slice 6 (done): running agents panel.** The last "system panels" piece
needing real backend work: `core/events.py`'s `EventBus` is pure
fire-and-forget (no history), so a client opening the side panel mid-run
saw nothing until the next event fired. `AgentCoordinator` now keeps an
in-memory `AgentRunStatus` per session in `self._active_runs`, updated
at each existing phase transition, with `run()`'s entire body wrapped in
`try/finally` so the entry is removed on every exit path (completion,
`deferred`, round-cap, or an exception) from one place rather than
duplicated cleanup. New `GET /api/agents/active` is gated on
`container.agent_coordinator is not None` — `agents.enabled` defaults to
`false`, so out of the box this correctly reports "disabled," same
opt-in pattern as slice 5. `hooks/useAgentRuns.ts`/
`components/AgentRunsPanel.tsx` add a fourth `SidePanel` section
(session id, human phase label, elapsed time), same polling-while-open
pattern as slice 5. Live-verified with `agents.enabled=true` and a real
multi-step task (git status + directory listing): watched
`/api/agents/active` progress through real phases
(architect → planning → executing (devops) → reviewing) via curl, then
repeated the same in the browser — phase and elapsed time updating
correctly, clearing once the turn finished — and confirmed the default
disabled config renders the honest "disabled" message in both dev and
production builds.

**Slice 7 (done): microphone level meter.** The last "system panels"
item, and the one flagged from the start as needing genuine new DSP
work — `voice/audio_io.py` captured raw frames but computed no RMS/
level anywhere. `voice/dsp.py`'s new `compute_level()` is a pure,
dB-mapped RMS function (-60dBFS..0dBFS → 0..1 — a raw linear bar would
look almost always-empty at normal speech RMS). `VoiceLoop` computes/
throttles (~10Hz)/publishes a new `voice.mic_level` event from **both**
frame-consuming loops — `_run()` (idle/listening) and
`_monitor_barge_in()` (speaking, when barge-in enabled) — deliberately
including the barge-in path so the meter doesn't go visibly frozen every
time Bruce talks. Computed from the raw pre-AGC frame, since AGC's job
is to flatten level variation before STT/VAD see it. No new WS route —
rides the existing `/api/ws/voice-events` channel.
`hooks/useVoiceEvents.ts`'s already-open WS connection gets one more
message branch; `components/MicLevelPanel.tsx` is a fifth `SidePanel`
section, and the only push-driven one (not polled — a level meter needs
push updates to look alive). Live-verified against the real voice
pipeline with a real microphone (not synthetic test frames): watched the
level genuinely fluctuate with real ambient room noise in both the dev
server and the production build.

**Slice 8 (done): audio-reactive lip-sync.** The last named-but-deferred
Phase 6 piece besides camera/bloom post-processing (still future work).
`AvatarCore.tsx` is a deliberately faceless "energy core" — no mouth
mesh, no rig — so lip-sync means driving its existing `distort`/glow
material parameters from real TTS playback loudness, not phoneme/viseme
animation. `voice/pipeline.py`'s `on_chunk_played` (already firing per
~100ms playback sub-chunk for the echo-canceller reference buffer) now
also publishes `voice.tts_level`, mirroring `voice.mic_level` exactly —
though since `AudioIO.play()` runs on a worker thread, the publish is
scheduled back onto the event loop via
`asyncio.run_coroutine_threadsafe` rather than awaited directly.
`useVoiceEvents.ts` gains a `ttsLevel` state threaded through
`Scene.tsx` into `AvatarCore.tsx`, which reads it live inside its
existing per-frame loop and boosts `distort`/`emissiveIntensity` above
the speaking state's static baseline only while actually speaking —
every other state is unchanged. Live-verified with real voice enabled
and real speech: a real conversation turn completed with real TTS audio
playing back correctly through the updated pipeline.

## Phase 7 — Skills / workflow-learning system
Detects repeated workflows (deploys, log checks, PR reviews, etc.) and *asks*
before turning one into a reusable Skill — never automatic. Skills carry
safety classification (read-only → critical), rollback strategy, required
confirmations, and are editable/exportable/importable as JSON/YAML. Critical
skills always re-confirm, every time, no exceptions.

**Slice 1 (done): persistent tool-call history.** Before any detection
could exist, there was nothing to detect patterns *in* — confirmed by
reading the code, not assumed: `core/events.py`'s `EventBus` is pure
fire-and-forget, `memory/models.py`'s `ConversationTurn` only stores raw
dialogue text, and `automation/models.py`'s `PendingAction` only covers
calls that needed confirmation. Same shape of gap as Phase 6 slice 4's
GPU/CPU/agent-state research — asked the user where to start, and
(mirroring "infra first" for Phase 6) they chose the same answer: build
the missing data source first, no detection or Skill concept yet. New
`skills/` package (mirrors `agents/` as this phase's dedicated home):
`skills/models.py`'s `ToolCallLog` is a plain append-only log sharing
`memory.models.Base`, same pattern as `PendingAction`; `skills/
history.py`'s `ToolCallHistory` wraps `record()`/`list_recent()`. Wired
into `ai/tool_loop.py`'s `run_tool_loop()` — the single choke point for
every tool call in the app (both the single-agent path and the
Coordinator's executor rounds go through it) — recording both
immediately-executed and confirmation-required calls, so the log is
complete regardless of which path a call took. New `GET
/api/skills/history` exists for verification and for whatever the next
slice needs to build against; deliberately no frontend panel yet,
matching Phase 6's "verify the data model before building UI on top of
it" pattern. Live-verified against the real backend: a real read-only
call (`get_current_datetime`) and a real confirmation-required one
(`run_shell_command`, approved through the real confirmation flow) both
show up correctly with the right `required_confirmation` value.

**Slice 2 (done): repeated tool-call sequence detection.** The first
real piece of "detect repeated workflows" — still no Skill concept, no
asking the user, no saving, per the user's own scoping choice.
`skills/detection.py`'s `find_repeated_sequences()` is a pure function
(no I/O) that N-gram matches over tool *names* (not exact arguments — a
workflow is the same workflow whether a commit message differs each
time), grouped by session so a match window never crosses a session
boundary — two unrelated sessions calling the same tool once each isn't
a workflow, it's coincidence. Intentionally the simplest defensible
first algorithm: exact match, not fuzzy/semantic, not argument-aware.
`skills/history.py` gained `list_all_chronological()` (oldest-first,
unlimited — `list_recent()`'s newest-first/capped shape is for "what
just happened" glances, wrong for a detector that needs the full
history). New `GET /api/skills/patterns` runs the detector over real
history; still no frontend, same "data model before UI" call as slice 1.
Live-verified against the real backend: two real chat turns in one
session each produced a real `get_current_datetime` call, and the
route correctly detected the repeated sequence across real,
independently-created sessions.

**Slice 3 (done): Skill data model + create/list/delete.** The actual
Skill concept — safety-classified, storable, deletable. Still no "ask
the user" trigger (user's explicit scoping choice: no scheduler/
background job exists anywhere in this codebase yet to drive a real
proactive-ask experience, so this is the storage layer a future asker
calls into once one exists). `skills/store.py`'s `SkillStore` computes
a skill's safety level as the **max** `SafetyLevel` across every tool
in its sequence — a skill is only as safe as its riskiest step — with
an unknown tool name defaulting to `HIGH`, not the permissive
`READ_ONLY`, matching this codebase's existing "unknown risk defaults
to confirm-required" convention. New `POST`/`GET`/`DELETE /api/skills`;
`GET /api/skills/patterns` gained an `already_saved` flag per pattern
so a future asker can skip patterns that already have a skill.
Deliberately no execution yet (so "critical skills always re-confirm"
has no enforcement point — real future work, not dropped) and no JSON/
YAML file export/import (the REST API's JSON bodies already serve that
purpose). Live-verified against the real backend: a skill built from
`get_current_datetime` came back `READ_ONLY`, one built from
`run_shell_command` came back `HIGH`, and the `already_saved` flag
correctly flipped true/false as a matching real skill was created and
deleted against real detected pattern data.

**Slice 4 (done): Skill execution.** The piece that makes "detect → ask
→ save" worth doing — actually running a saved Skill. Reuses the app's
existing tool-execution and confirmation machinery: `skills/runner.py`'s
`run_skill()` mirrors `ai/tool_loop.py`'s exact per-call logic (real,
current `SafetyLevel` per tool, deferred via `PendingActionManager` if
it requires confirmation, executed via `plugins.call_tool()` otherwise,
recorded either way). Halts at the first step needing confirmation, no
automatic resume after approval — the same deliberate choice
`ai/conversation.py` already documents for the regular tool-chain loop,
not a new pause/resume engine. Since a `tool_sequence` stores tool names
only (slice 2's argument-blind design), running a skill takes fresh
arguments per step at call time. "Critical skills always re-confirm"
needed no new code — `requires_confirmation` is already unconditional
for every call, and there's no confirmation-skip fast-path anywhere in
this codebase to begin with. New `POST /api/skills/{id}/run`.
Live-verified against the real backend, including genuine interop: a
real `run_shell_command` skill halted with a real `PendingAction`,
which was then approved through the existing, unmodified `/api/actions/
{id}/approve` route and actually executed (real `dir` output) — proving
the two systems work together, not just independently.

**Slice 5 (done): Skills side panel.** Connects the fully working
backend (slices 1-4) to the UI, closing the loop on "detect → ask →
save → run" — "Save as Skill" on a suggested pattern is the literal
ask the roadmap has described since slice 2. A 6th `SidePanel` section
(System, Microphone, Agents, **Skills**, Memory, Plugins), following the
established fetch-on-active pattern (not polled) since skills/patterns
don't change externally at System/Agents' frequency. `useSkills.ts`
deliberately combines both `GET /api/skills` and `GET /api/skills/
patterns` into one hook so saving a pattern updates both lists together
(the pattern's `already_saved` flips, the new skill appears) from a
single refetch. The run form uses a raw session-id input plus a JSON-
array textarea for arguments, matching `PendingActionCard.tsx`'s
existing precedent of raw JSON over a generated form — a genuine
per-tool-schema form would need parameter introspection the API doesn't
expose. Live-verified end-to-end in the browser against the real
backend and a real production build served through `uvicorn`: a real
repeated `get_current_datetime` pattern appeared under Suggested, was
saved and moved to Skills with a real refetch-confirmed `already_saved`
flip, ran successfully with real results rendered; a `run_shell_command`
skill halted with a real deferred `pending_action_id` shown in the UI,
which was approved through the existing `/api/actions/{id}/approve`
route and actually executed (real `echo` output); two-click delete
verified against both skills.

## Phase 8 — Remote access & containerized architecture
Authenticated local API server reachable from phone/tablet/other machines.
Each major component (gateway, LLM, speech, vision, memory, RAG, automation,
scheduler, notifications, plugins, GUI backend) becomes an independently
restartable/updatable service via Docker Compose, with Kubernetes as a later
option once there's an actual need for it.

**Slice 1 (done): API token authentication.** Every route, including all
four WebSocket streams, was completely open — safe only because uvicorn
defaulted to loopback binding. Reaching Bruce from a phone/tablet needs
binding to the LAN interface, which would otherwise expose everything
(chat, memory, arbitrary shell-command skills) to anyone on the
network. This is the blocking prerequisite for "reachable from other
machines," done before any Docker/microservices work: a single shared
bearer token (matching this project's local-first, single-user posture
— the same spirit as Jupyter's/Home Assistant's long-lived token, not
multi-user OAuth), off by default so the existing loopback-only dev
workflow is fully backward compatible. HTTP routes are gated via a
`require_token` dependency wired once in `create_app()`; each WebSocket
route checks the token from a query param before `accept()` (browsers
can't set headers on a WS handshake) — which required splitting each
websocket route file's router in two, since FastAPI can't resolve an
HTTP-shaped `Request` dependency against a websocket scope.
`ServerConfig.host`/`.port` existed but were dead (nothing read them —
the real bind address came only from a CLI `--port` flag); a new
`bruce-serve` entrypoint (`main.py`'s `run()`, wired via
`pyproject.toml`) is the first thing to actually read them, which
matters because `lifespan()`'s new safety guard — refusing to start if
`server.host` is non-loopback and no token is set — needs `host` to be
the real, single source of truth for bind address. Live-verified in the
browser across all three configurations: no token configured (behavior
unchanged), a token configured against the dev server (`TokenGate`
blocks until unlocked, and a real `automation.action_resolved` event
delivered live over the authenticated `/ws/action-events?token=...`
connection rendered as a real pending-action card), and the production
build served through `bruce-serve`.

**Slice 2 (done): headless/chat-only Docker container.** The roadmap's
original "every major component as an independently restartable Docker
service" vision turned out to conflict with what Bruce actually is:
one Python process (voice/vision/search are in-process `asyncio.Task`s,
not separate services, and LLM/embedding/vision inference is already
fully external over HTTP to a separately-run Ollama — there's no
in-process model server to split out), and the plugins that make it
JARVIS-like — `desktop_plugin.py` (window/clipboard/volume/brightness/
notifications via `pywin32`/`pycaw`/`screen-brightness-control`/
`winotify`), `screen_plugin.py`/`vision/pipeline.py` (real screen
capture via `mss` + focused-window detection via `win32gui`), and
`terminal_plugin.py` (`powershell`/`cmd`/`wsl.exe` by name) — are all
Win32/COM/GDI or real-desktop-session dependent, with no Linux
equivalent. Voice needs a real microphone, which a bare container
doesn't have either. Rather than drop Docker from the roadmap or force
a doomed full containerization attempt, the chosen scope is a **headless/
chat-only container mode**: one genuinely portable service running
chat + memory/RAG + skills + the 8 OS-independent plugins (`datetime`,
`system_info`, `file_ops`, `repo`, `search`, `mcp`, `web`, `news`),
with desktop/screen/terminal/voice/vision staying exactly as they are,
native on the Windows host — a new deployment *option*, not a
replacement for `bruce-serve`.

Getting there needed real code fixes, not just a Dockerfile:
`plugins/manager.py` imported all 11 builtin plugin modules eagerly at
its own top level regardless of `settings.plugins.enabled`, so
`desktop_plugin`'s Windows-only imports executed the instant the app
started; `plugins/sandbox.py`'s Job-Object confinement had an
unconditional `pywin32` import with no platform guard, breaking even
`repo_plugin`/`system_info_plugin` (which don't themselves use
anything Windows-specific) purely at import time; `voice/factory.py`/
`vision/factory.py` imported their entire pipeline stacks at module
top level despite their own docstrings claiming this was already
deferred. All three are now genuinely lazy — a real fix independent of
Docker, not a container-only hack. New `Dockerfile` (editable install,
since `PROJECT_ROOT`'s path math assumes the `src/bruce/` layout a real
wheel install breaks), `docker-compose.yml` (points at the host's own
already-running Ollama via `host.docker.internal`, not a containerized
one), `.dockerignore`, and a new regression test
(`test_plugin_manager_lazy_imports.py`) guarding the exact invariant
this depends on. Live-verified with a real `docker compose build`/`up`:
clean startup with exactly the 8 headless plugins, correct auth gating,
a real chat reply through `host.docker.internal` to the host's Ollama,
a real `git`-backed `repo_plugin` tool call executing cleanly, and data
volume persistence confirmed after `docker compose down`.
