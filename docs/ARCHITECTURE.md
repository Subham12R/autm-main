# Architecture

Autm is two processes on one Mac. A **Swift app** owns everything macOS grants permissions to: the notch, the microphone, the Accessibility API and the input events. A **Python backend** owns the models and the decisions. They talk over a loopback WebSocket. Nothing leaves the machine.

```
┌──────────────────────────── autm-main.app (Swift, signed "Autm Dev") ────────────────────────────┐
│  Notch UI (NSPanel + SwiftUI)   Voice (SpeechAnalyzer, hotkeys, wake word)   Onboarding          │
│  BackendBridge ── approvals, stop, queue display          ControlService ── AX tree, actions      │
│                                                           SafetyGate ── independent guardrail    │
│  BackendProcess (spawns + restarts the backend)           Recorder ── "learn this" demonstrations│
└───────────────▲──────────────────────────────────────────────────────▲───────────────────────────┘
                │  ws://127.0.0.1:<random port>/?token=<per-launch>     │  AX / CGEvent / osascript
┌───────────────┴───────────── python -m autm (uv, Python 3.13, MLX) ───┴───────────────────────────┐
│  server.py ── TaskQueue (one at a time, 5 waiting) ── AgentLoop (routing ladder)                   │
│  actor/ ── Laya-first clicking     agent/apps ── app scripting     agent/terminal ── shell         │
│  models/ ── Laya (always loaded)   Gemma (on demand)   learn/ ── teach, author, train, adapters    │
│  guard.py ── redaction             prompts.py ── every model prompt                                │
└────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

## Process model

- **The app starts the backend.** Release builds run the Python embedded in the app (`Contents/Resources/python` + `backend`, made by `scripts/bundle.sh`); dev builds run `uv run --project backend python -m autm`. Either way `BackendProcess` passes a random free port and a random token in the environment (`AUTM_PORT`, `AUTM_TOKEN`, `AUTM_PARENT_PID`). It restarts the backend with backoff if it exits. The backend exits if the app goes away.
- **Loopback only, token required.** `server.py` binds to `127.0.0.1` and refuses any connection without the token (constant-time compare). Terminal commands run with an environment that doesn't contain the token.
- **Permissions stay with the app.** Accessibility, Screen Recording and Microphone belong to the signed app bundle. AppleScript adapters run `osascript` from the backend, and macOS attributes those child processes to autm-main, so Automation prompts name Autm.

## Protocol

`protocol/messages.schema.json` is the single source of truth. `protocol/gen.py` generates `AUTM/Bridge/Protocol.swift` (Codable) and `backend/autm/protocol.py` (pydantic), so the two sides can't drift. The schema also holds `x-guardrails`: the risk words and risky key combos both sides enforce.

Messages are JSON envelopes `{id, type, payload, reply_to?}`:

| Direction | Messages |
|---|---|
| app → backend | `hello`, `user_task`, `cancel_task`, `voice_state`, `permission_status`, `confirm_result`, `ask_result`, `recording`, `settings_action` |
| backend → app | `hello_ack`, `ui_state`, `task_started`, `task_progress`, `task_finished`, `task_queued`, `speak`, `confirm`, `ask`, `record_start`, `record_stop`, `settings_info` |
| backend → app (request/reply) | `get_tree` → `tree`, `act` → `act_result`, `get_screenshot` → `screenshot`, `widget` → `widget_result` |
| both | `error` |

`act` errors come back as `"code: message"`. The codes are `permission_denied`, `node_not_found`, `app_not_found`, `timeout`, `invalid_args`, `unsupported`, `needs_confirmation`, `denied` and `app_changed`.

## A task, end to end

1. **Input.** You hold ⌥Space, say "Hey Autm…", or type in the notch. Speech is transcribed on device (`SpeechAnalyzer` with volatile results for a live preview; `SFSpeechRecognizer` before macOS 26).
2. **Queue.** `TaskQueue` runs one task at a time. New requests wait (up to 5) and are never merged into the running one. Spoken "stop" and "stop everything" are recognized before queueing. ⌥Esc / ⌥⇧Esc send `cancel_task` and also stop on the Swift side, even if the backend hangs. Once stopped, Swift refuses that task's remaining actions.
3. **Dictation guard.** Long voice input (over 12 words) must read as an instruction to Laya (p ≥ 0.5) before anything runs, so dictation caught by the wake word doesn't get executed.
4. **Routing ladder** (`AgentLoop._route`). The first rung that matches wins:

   | # | Rung | Cost |
   |---|---|---|
   | 1 | "learn this" / "practice" / "roll back the training" | regex |
   | 2 | A taught skill's trigger phrase | regex |
   | 2b | Compound request whose every part is its own instruction ("set a 25 minute timer and play my liked songs"): each part routed and run in order | regex |
   | 3 | A tool's exact phrase: "what's the weather", "set a timer for 5 minutes", "start a pomodoro", "move my 3pm to 4" (`tools/select.by_rule`, anchored so "open calendar" still opens the app) | regex |
   | 3a | A question about the screen ("what's on my screen", "explain this error"): eyes (`agent/screen.py`) | regex |
   | 3b | Exact rules: open X, press ⌘T, type "…" | regex |
   | 4 | App tools: the named, front or claiming app's own actions plus the tools that belong to it (Notes › find / append, Music › like) | regex, then a Laya choice if ambiguous |
   | 4b | Any other tool, said differently ("is it chilly outside", "hold the countdown for a sec"): Laya over every tool; Gemma's tool call among Laya's top 5 when Laya is unsure; then policy (`tools/select.by_laya`) | ~0.3–0.7 s |
   | 5 | A taught skill, said differently | Laya yes/no (p ≥ 0.70) |
   | 6 | Keyword hints (terminal, form, compose, UI verbs) | substring |
   | 7 | Laya route: one yes/no per skill, best wins | ~20 ms |

   While routing runs, the frontmost app's tree is already being fetched (`prefetch`).
5. **Handler.** One of `open_app`, `key`, `type_text`, `adapter`, `ui_action`, `form_fill`, `compose_text`, `terminal`, `workflow` or `teach` runs. Each sends `task_progress` lines to the notch. Every handler except teaching has an overall limit of 150 seconds.
6. **Finish.** `task_finished {ok, summary}` shows in the notch, and the mascot reacts (`done`, or `alert` on failure; see [BRAND.md](BRAND.md#states)).

## The two models

| | Laya (`laya-mlx`) | Gemma 4 E2B (`mlx-community/gemma-4-e2b-it-4bit`) |
|---|---|---|
| Role | **Decides and acts**: routing, which element, did it work, which field gets which value | **Writes**: message text, a shell command, a one-line answer, form values not in the request, skill authoring |
| Kind | ModernBERT encoder (421M) + small decision head; typed `choice` / `noul` questions with calibrated probabilities; 512-token context | 2B instruction-tuned LLM, 4-bit, text only, thinking off |
| Lifetime | Loaded at startup, always resident | Loaded on first need, unloaded after 5 idle minutes |
| Measured here | ~1.2 s load; ~12–20 ms per routing decision; ~49 ms for one step over 40 elements | 2.4–3.1 s load; ~30 ms to first token with the per-skill prefix cache; ~84 tokens/s |
| Prompts | Fixed question wordings in `prompts.py` (`LAYA_*`), identical at run time and in training data | One system prompt per skill in `prompts.py` (`GEMMA_SYSTEM`) |

Both models run in a single worker thread (`models/base.ModelWorker`), so MLX calls never overlap.

**Laya never sees free text it would have to obey,** only short states and fixed questions. **Gemma never clicks.** Its output is either typed into a field Laya chose, shown to you, or (for a shell command) checked by the terminal policy. Untrusted text reaching Gemma is wrapped in `<screen>`, `<output>`, `<recording>` or `<form>` tags, and the shared preamble tells it that tagged text is data. See [SAFETY.md](SAFETY.md).

## The actor: clicking with Laya (`backend/autm/actor/`)

For anything inside an app that its scripting doesn't cover:

1. **Observe.** Swift's `AXTree` returns a semantic snapshot of the frontmost app. Each node has a real `label` (from the linked title element, nearby text or placeholder), `context` (a breadcrumb such as "Toolbar" or "Sheet: Save"), a normalized `kind`, its state, AX `actions` and a stable `identifier`. Electron and Chromium apps are switched into accessibility mode on first contact. Menus are flattened into paths like "Format › Font › Bold". A per-app cache only re-reads windows that changed. Field values are never read from secure (password) fields.
2. **Intent** (`intent.py`). Rules split the request into steps of `{verb, target words, values}`, for example "reply to Sam saying I'll be late" becomes press *reply*, then type ⟨write⟩.
3. **Match** (`matcher.py`). Every element is scored without an LLM: word and synonym overlap with label and context, how well its kind fits the verb, and cosine similarity from Laya's encoder (embeddings cached per label).
4. **Decide** (`decide.py`).
   - A clear winner (gap to second place ≥ 0.15) is used directly.
   - In a near-tie, Laya answers yes/no on the top 3: "Using the ⟨element⟩ does: ⟨step⟩". The best one wins if it's ≥ 0.60 and ahead by 0.10.
   - Otherwise the notch asks you which one, and your answer is logged as a training label.
5. **Act.** The element is pressed through AX where it supports it, otherwise clicked. Text is typed, keys sent or a menu picked. Risky steps go out with `requires_confirm`, so Swift shows Approve / Deny first.
6. **Verify.** The snapshot is compared before and after, with a Laya yes/no ("The step … worked.") as the fallback.
7. **Text.** When a step needs words that aren't in the request, `text_need.py` asks Gemma. It's the actor's only path to Gemma.

Forms (`forms.py`) are filled by type: each field's type comes from its label (first name, email, phone, city, zip…) and values come from typed entities in the request. Laya only resolves ambiguous pairings ("The form field … should be filled with …").

**Benchmark** (`scripts/dev.sh bench --laya`), 39 steps over 4 built-in fixtures (Mail, Finder, System Settings, a web form): 97% top-1, 7.6 ms p50 and 39 ms p95 per decision, 0 Gemma calls. The fixtures are hand-built; `AUTM_CAPTURE=1` saves real snapshots from your apps as new fixtures.

**Multi-step requests in apps without an adapter** (`agent/planner.py`): when the rule parser can't
split a request ("search for RG and send him hi"), Gemma gets the request and a compact list of
what's on screen (untrusted data) and writes short step phrases (`click “RG Bhaiya”`, `type “hi” into
“Message”`, `press return`). Each phrase goes through the same parser and Laya actor as a spoken
step. It runs in rounds: do the steps, re-read the screen, plan what's left, until Gemma returns no
steps (at most 3 rounds). A plan stops before any send/delete/buy step the request didn't ask for,
and Return after typing into a message field always asks first.

**App adapters that drive the UI**: WhatsApp has no scripting, so its adapter uses the accessibility
tree (chat list buttons, `NavigationBar_HeaderViewButton`, `ChatBar_ComposerTextView`); Spotify's
search opens `spotify:search:` and double-clicks the best result row, then checks the current track.
`AUTM_DEMO=inspect:<bundle>` saves an app's element list (personal text masked) to build these.

**Follow-ups** (`agent/conversation.py`): "bit more", "again", "play it" are resolved against the
previous request for 3 minutes.

**Not implemented:** vision fallback for apps with no usable Accessibility tree (games, some canvases). Those tasks fail with a message instead of guessing coordinates.

## Learning (`backend/autm/learn/`)

- **Teach.** "Learn this" makes `Teacher` send `record_start`. Swift's `Recorder` listens for global mouse-downs and resolves the exact element under the cursor (`AXUIElementCopyElementAtPosition`). An `AXObserver` reports focus, value, menu and window changes; secure-field values are skipped. "Done" sends `record_stop` and the recording comes back.
- **Author.** `author.py` turns the recording into draft steps (element identifier, label, context). Gemma names the skill and writes trigger phrases, parameters, and where each typed value comes from (`fixed`, `param` or `write`). Typed values that look secret are never stored; they become a parameter asked for at run time. The skill is saved as `skills/<name>.yaml`. Synthetic training data is generated from the recorded snapshots: paraphrased instructions against the real element, sibling and look-alike negatives, "done" and "runs the skill" yes/no pairs.
- **Train.** `jobs.py` runs `train.py` in a subprocess. MLX fine-tunes only Laya's head (`head`, `scorer`, `act_head`) with the encoder frozen, mixing in replay data so other skills aren't forgotten. The new head is **kept only if** it improves held-out loss (≤ 98% of the old loss) and agrees ≥ 95% with the old model on replay rows where the old model was confident. Kept heads are saved as `laya-adapters/vN.safetensors` and hot-swapped into the running Laya. "Roll back the training" returns to the previous one. A full run takes about 20 s here.
- **Run.** A taught skill runs through the same actor. Elements are found by identifier, then label and context, never coordinates, so layout changes don't break it. Gemma is asked only for `write` values.
- **Corrections.** Every decision and its outcome goes to the decision log. Your answers to "which one?" and denied or redone steps become labels for "practice".

**Synthetic data** (`learn/synth.py`, `scripts/dev.sh synth`): screens modelled on 16 real apps
(WhatsApp and Spotify from their real trees), many phrasings per task, options from the matcher's
own top candidates (realistic near-misses), plus routing and dictation-guard examples. Telegram,
Discord and Calendar are never trained on, to measure transfer. `learn/evaluate.py`
(`scripts/dev.sh laya-bench`) scores the shipped head against the current one.

Measured caveat: with little data, fine-tuning keeps general accuracy (98% replay agreement) but improves hard phrasings only slightly. Teaching mostly pays off through the saved workflow, and training is a bonus.

## Data on disk

`~/Library/Application Support/Autm/` (override: `AUTM_DATA_DIR`). The folder is mode 0700.

| Path | Contents |
|---|---|
| `decisions.jsonl` | One line per actor decision and outcome: task, step, app, option labels and contexts. Field contents are dropped; text is redacted. |
| `skills/<name>.yaml` | Taught workflows |
| `skills/<name>.examples.jsonl` | Training examples for that skill |
| `laya-adapters/vN.safetensors`, `current` | Fine-tuned heads and which one is active |
| `fixtures/` | Snapshots saved with `AUTM_CAPTURE=1` |

Logs go to the macOS unified log (`subsystem == "autm"`; `scripts/dev.sh logs`). Backend log lines pass through the redaction filter.

## File map

### Swift (`AUTM/`)

| Folder | What's there |
|---|---|
| `App/` | `AUTMApp`, `AppDelegate`: startup, debug flags, wiring; `StatusMenu`: the menu-bar item |
| `Settings/` | Settings window (`SettingsView`, `SettingsModel`, `SettingsWindow`): Swift shows it, the backend owns the data (`settings_action` → `settings_info`). Exception: the mascot color (General › Appearance) is a UI-only preference in UserDefaults (`AUTMAgentColor`) |
| `Notch/` | Notch panel and shape, state machine, task feed, confirm / ask views, queue |
| `Agents/` | The mascot: a notch-shaped head with a screen face. `AgentStyle` (graphite shell, user-chosen face color), `BlobPoses` (state table), `BlobView` (shaded Canvas renderer), `BlobLife` (gaze wander, blinks), `BlobDevBoard` (preview). See [BRAND.md](BRAND.md) |
| `Voice/` | Audio capture, `SpeechAnalyzer` and legacy transcribers, wake word, hotkeys, spoken approvals (`VoiceController`) |
| `Bridge/` | `BackendProcess` (spawn), `BackendClient` (WebSocket), `BackendBridge` (routing messages, approvals, stop), generated `Protocol.swift` |
| `Control/` | `AXTree` (snapshots), `NodeRegistry`, `Actions` (CGEvent / AX), **`SafetyGate`**, `Recorder`, `ScreenCapture`, permissions |
| `Onboarding/`, `Theme/` | First-run flow; aurora gradient (Metal), glass tiles, buttons |
| `Assets.xcassets/` | The app icon, generated by `scripts/brand.py` |

### Python (`backend/autm/`)

| Path | What's there |
|---|---|
| `server.py`, `__main__.py` | WebSocket server, sessions, startup |
| `protocol.py` | Generated message models + guardrail lists |
| `prompts.py` | **Every model prompt**: Laya question wordings, Gemma system prompts, untrusted-data wrappers |
| `guard.py` | Redaction, secret detection, private folders, log filter |
| `settings.py` | Settings window backend: skills, models, training versions, decision log; `settings.json` preferences |
| `control.py` | `Control`: typed wrappers for `get_tree` / `act` / `widget` |
| `agent/notch_pipeline.py`, `agent/chat.py` | Notch decisions (rule → Laya → policy); Ask Autm |
| `agent/` | `loop.py` (routing + handlers), `queue.py`, `rules.py`, `policy.py` (terminal policy + thresholds), `terminal.py`, `osa.py`, `apps/` adapters (`apps/notch.py`: notch widgets) |
| `actor/` | `intent`, `matcher`, `decide`, `forms`, `actor`, `text_need`, `log` (decision log), `bench`, `fixtures` |
| `perception/` | Snapshot → elements, tree pruning |
| `models/` | `base.ModelWorker`, `laya.LayaDecider`, `gemma.GemmaWriter` |
| `learn/` | `teach`, `author`, `workflow`, `data`, `train`, `jobs`, `adapters` |
| `bench.py` | Model latency benchmark |

### Other

| Path | What's there |
|---|---|
| `scripts/` | `dev.sh` (dev helpers), `package.sh` / `bundle.sh` / `sign.sh` (release build), `brand.py` (logo + app icon from the mascot's geometry) |
| `docs/brand/` | Logo, app icon, mascot states and colors (generated) |
| `protocol/` | `messages.schema.json` (source of truth) and `gen.py` |
