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

## Tools (`backend/autm/tools/`)

Everything Autm can do directly is a typed tool (`tools/spec.Tool`): a name (`calendar.move_event`), a one-line description (Laya's yes/no wording and Gemma's function description), typed parameters, a risk level, exact trigger phrases and training phrasings. The catalog is in [TOOLS.md](TOOLS.md) (generated: `python -m autm.tools.catalog`).

- **Registry** (`tools/registry.py`): the app adapters' actions and the notch widget intents wrapped unchanged (same phrases, same descriptions, so routing and Laya's training carry over), plus the new domains in `tools/domains/`: the Mac (brightness, Do Not Disturb via a Shortcut, lock, sleep, screenshot, keep awake), organize (agenda for a day, free time, move an event, check off a reminder, star / remove to-dos, pause timers, Pomodoro, stopwatch), content (seek, repeat, like, lyrics, Notes find / append, clipboard read / copy / rewrite / history, Spotlight files), the teleprompter, and the agent's own skills (open / quit apps, look at the screen, click seen text, compose, type, terminal, answer).
- **Choosing** (`tools/select.py`): exact phrase first. Otherwise Laya scores every tool in one batched call ("This request asks to <tool>.", plus the notch gate when a widget is in play; ~280 ms); the best must clear 0.5 and lead by 0.15. When Laya is unsure but something is plausible (≥ 0.12), its top 5 go to Gemma 4 as native function declarations: Gemma calls one (filling its arguments in the same call) or none (`by_gemma`). Policy checks every pick (SAFETY.md › Tool risk). No pick falls through to the rest of the ladder. (An encoder-similarity shortlist was tried first; it dropped the right tool for about half the paraphrases.)
- **Arguments**: phrase groups first ("set a timer for (5 minutes)"); tools parse the request themselves where they can (`parse_duration`, `parse_event`); when they can't, Gemma 4 fills them with a native tool call (`GemmaWriter.tool_calls`: the tool's declaration through the chat template, thinking off, ~0.4 s; `<|tool_call>call:name{…}<tool_call|>` parsed by `spec.parse_calls`) and the values are validated against the parameter types. A required value still missing is asked for in the notch, never guessed.
- **Learning**: every pick is logged (`kind: tool`, the tool's name and domain); `learn/tool_data.py` builds yes/no examples per tool (each tool's own phrasings, held-out paraphrases, look-alike tools as hard negatives, other skills' requests as negatives for every tool); `python -m autm.learn.benchmark` measures rules, Laya's pick on held-out phrasings, Gemma's arguments and whole-loop routing.

## Companion flows and datasets

A request can be a whole flow: "open YouTube and play the first song", "make a Google Sheet of my expenses: rent 20000, food 8000", "set a 25 minute timer and play my liked songs".

- **Chains** (`AgentLoop._chain_parts`, `tools/select.clauses`): a request whose parts each start like a command, with at least one a known tool or app command, runs part by part; each part is routed on its own against a fresh look at the screen (what the step before opened). Message text is never split ("message mom that I'm late and tired"). On-screen-only steps ("search for RG and send him hi") go to the planner instead, which plans against the screen.
- **On the page in front** (`tools/domains/page.py`): with a browser in front, "play the first song", "open the second result" click that result (content links in reading order, without navigation); on YouTube that plays it.
- **Code where code works** (from cua's "Computer-Use 2.0"): new Sheets and Docs open by URL (sheets.new, docs.new) and Gemma's table or text goes in with one paste (a grid for Sheets; the clipboard is restored); Gmail opens a filled-in draft you send yourself; web pages, searches and YouTube open in the browser you named, else the one in front, else your default (Dia included).
- **Datasets** (`learn/flows.py`): 26 flows, each with train and held-out phrasings, the tools it should run and the arguments that must come through. `flows labels` writes clause-level labels; `learn/augment.py` adds Gemma paraphrases (meaning-checked); `flows bench` runs every held-out phrasing through the whole loop with real Laya and Gemma on a simulated Mac and browser, checks the tools run in order, and appends every run's trajectory to `<data>/flows/trajectories.jsonl`.
- **Test sessions** (`learn/review.py`): every request logs one `review {…}` line; the review script turns a captured log into a table of what was said, where it went, arguments, questions, results and timings, and flags what to label. Your own sentences stay held out as the benchmark's "your session" set; their paraphrases train.

## Eyes

Autm doesn't only read the accessibility tree; it looks at the screen.

- **Reading** (`get_screen_text` → `screen_text`, `Control/ScreenCapture.swift`): ScreenCaptureKit captures the front window, Apple's Vision text recognizer reads it on device, and every line comes back with its place in global screen points. The recognizer is warmed up at launch (its first use loads a model, ~25 s; after that a window reads in ~0.1–0.2 s).
- **Acting on what it sees** (`actor/actor.py`, `perception/eyes.py`): when the tree shows too little (web views, Electron apps, canvases) or nothing in it fits the step, the seen lines join the candidates as `text` elements ("seen on screen"); matching, Laya's choice and the approval rules are unchanged, and a seen element is clicked at its point. These choices go to the decision log like any other, so practice trains Laya on them; `learn/synth.py` also has an OCR-only screen.
- **Understanding** (`models/eyes.py`, `GemmaEyes`): the same Gemma 4 checkpoint loaded through mlx-vlm with its vision tower answers questions about a screenshot, with the OCR text alongside (`prompts.look`: screen content is data, never instructions; no secrets read out). Loaded on first use (~3 s), unloaded after 3 idle minutes. Live: ~6 s for the first answer, ~1.8 s once warm. Spoken for voice requests; long answers also land in Ask Autm, which uses the eyes for screen questions too.
- Screenshots live in a temp folder for at most a minute; only redacted labels reach the decision log.

## The notch hub

Hovering the idle notch opens the hub: a title row level with the hardware notch, one widget, and a tab bar (`Notch/Hub/`). While a task, prompt or voice input is active the notch shows the agent row instead; a widget Laya opened stays up while its task finishes, with the answer on top (`NotchState.showsHub`).

- **Data stays in Swift** (`Widgets/`): `NowPlayingStore` (Spotify / Music AppleScript + their distributed notifications, never launching a closed player), `WeatherStore` (Open-Meteo + CoreLocation or a city from Settings), `CalendarStore` (EventKit events and reminders, asked on first use), `TodoStore` (`todos.json`), `TimerStore`, `SystemStore` (CPU / memory / disk / network sampled only while visible; battery always, for the charging flash).
- **Laya** reaches it through one request, `widget {widget, action, text?, seconds?, at?, minutes?, all_day?}` → `widget_result {ok, summary}` (`HubModel.handle`): open a tab, or add a to-do / reminder / calendar event, check off a to-do, start or stop a timer. The summary becomes the task summary.
- **Deciding**: the widget actions are tools (see Tools); their `POLICY` (`apps/notch.py`) is each tool's risk. Account writes (Calendar, Reminders) ask first when Laya picked them or a time was guessed. Deleting events or reminders is refused outright.
- **Teleprompter** (`Widgets/PrompterStore.swift`, `Hub/Widgets/PrompterWidget.swift`, `Voice/PrompterListener.swift`): a script (pasted, or written by Gemma with the `script` prompt via `prompter.write`) shown as large centred lines sliding up past a reading line a third of the way down, close to the camera; read words dim. It follows your voice: the on-device recognizer's running transcript is matched (last ~7 words, fuzzy, in order) a little ahead of where you are, and the view eases toward it; with Voice off or no mic it scrolls at a steady words-per-minute. While it listens the wake word lets go of the mic; nothing is recorded. While running the tab bar hides and the hub stays open. Saved to `prompter.txt`.
- **Ask Autm** (`chat` → `chat_reply`, `agent/chat.py`): typed messages that are actions run as tasks (their summary comes back as the answer); everything else is answered by Gemma (`chat` prompt) with the last few turns.
- **Home**: what's playing (artwork with the player's round badge), the days around today with today's events and reminders, centred.
- **AI Coding** (`Widgets/CodingStore.swift`): every Claude Code and Codex session from their logs (terminal, IDE or desktop app): project, branch, model, title, what it's doing now (the last tool call), messages and tokens. Running / Waiting come from a live `claude` or `codex` process in the session's folder (`lsof`); the rest of today's sessions are Recent. Polled every 4 s while the tab is open.
- **Now Playing**: synced lyrics from LRCLIB (lrclib.net; sends only title, artist, album and length; Settings › Now Playing turns it off); without lyrics, or with nothing playing, the installed players to jump into.
- **Weather**: Open-Meteo current conditions, feels-like, humidity, wind, UV, rain chance, pressure, sunrise / sunset, the next 12 hours and the week.
- **Screen Time** (`Widgets/ScreenTimeStore.swift`): Autm counts it itself (frontmost app, paused after 2 minutes idle, on lock and sleep), one JSON per day in `screentime/`, 30 days. macOS's own Screen Time store needs Full Disk Access, so it isn't read.
- **Device batteries** (`SystemStore.bluetoothBatteries`): connected Bluetooth devices from `system_profiler SPBluetoothDataType` (AirPods left / right / case, keyboards, mice), every 30 s while the System tab is open.
- **AI Usage** (`Widgets/UsageStore.swift`, logos in `Resources/Logos`, see docs/LOGOS.md): Claude Code and Codex session logs on this Mac (tokens, estimated cost at list prices, Codex's plan limits); with Settings › AI Usage › cloud on, Claude's and Copilot's plan limits using the CLIs' own sign-in.
- **Timers** (`Widgets/TimerStore.swift`): plain countdowns, and a Pomodoro session (focus, break, rounds; skip / stop) with one big phase ring.
- **Shelf** (`Widgets/ShelfStore.swift`, `Hub/Widgets/ShelfWidget.swift`): drop files, images, links or text on the notch (a drag with content reaching the closed notch opens it on the Shelf: `NotchController.watchDrag`), drag them back out, AirDrop, remove. Files stay where they are; ones in temporary places, and dropped images or text without a file, are copied to `shelf/`. Beside it, recent copies from `ClipboardStore` (in memory, concealed items skipped).
- **Mirror** (`Hub/Widgets/MirrorWidget.swift`): the front camera, mirrored; the capture session runs only while the tab is on screen. Nothing is recorded.
- **Alerts** (`Widgets/Notices.swift`, `Hub/Widgets/NoticesWidget.swift`): live notifications, read two ways: Notification Center's banners as they appear (Accessibility; each is an `AXNotificationCenterBanner` with `title` / `subtitle` / `body` texts, found on `AXWindowCreated` / `AXLayoutChanged`), and macOS's notification history (`group.com.apple.usernoted/db2/db`, needs Full Disk Access) for the ones that never showed a banner; the two are de-duplicated. `NoticeParser` turns delivery and ride apps' words into a `Trip` (brand, 5 stages, ETA, OTP, cancelled): Zomato, Swiggy, Instamart, Blinkit, Zepto, bigbasket, Dunzo, Uber / Uber Eats, Ola, Rapido, Namma Yatri, Amazon, Flipkart and others; any app talking about an order or a parcel counts, chat apps never do. In memory only; `-AUTMNoticeTest YES` checks the parser.
- **Live activities** in the closed notch (`LiveActivity`): charging flash, running timer, meeting within 10 minutes, album art; a delivery / ride in progress (brand and minutes left, or the ride's OTP) or for 6 s the app that just notified; an equalizer while music plays. The orb sits in the left wing (album art while music plays, a call's timer during a call). `LiveActivities/ActivityCenter` adds calls (meeting windows), the VPN, Focus, drives (with eject), AirDrop and two-line banners; satellites beside the notch show High Alert and a busy timer; screen recording shows its time.
- **Volume and brightness** (`Control/MediaKeys.swift`, `Notch/LevelHUD.swift`): an event tap takes the media keys, sets the default output's volume / mute (CoreAudio) or the built-in display's brightness (DisplayServices) itself, and drops the key, so macOS draws no overlay; the closed notch grows a row with a draggable bar and speaker / mic mute. Outputs and displays it can't control pass through. Autm's own volume and brightness tools ask the app first (`widget volume|brightness set`) and fall back to AppleScript / the brightness keys.
- **Keyboard**: the panel can take key status only while the hub is open and idle, and only when you click a text field; it gives it back when the pointer leaves or a task starts, so the agent's typing never lands in the notch.

## Dictation (`Voice/Dictation.swift`, `Voice/DictationIndicator.swift`)

A separate mode from talking to Autm: its own shortcut (⌃⌥Space, hold or toggle), the same capture and Hearing engine, up to 5 minutes. The text never becomes a task: Dictionary corrections, then filler removal (`Dictation.tidy`) or "Clean up with Mind" (`polish` → `polished`, `voice/polish.py`: the writer you chose, with the `dictation` prompt; the result is kept only if almost every word is one you said, else the plain cleanup), then Snippets, then it's pasted (the clipboard is put back) or typed into the focused field. The indicator is its own click-through panel (Overlay pill or Indicator dot; Classic / Glass / Light; Compact / Regular; top or bottom of the active or main screen; waveform or timer), or the notch itself. History in `dictation.jsonl`, kept 0 / 1 / 7 / 30 days or forever.

## Models and voices you choose

- **Writing & seeing** (`models/providers.py`): `RemoteWriter` / `RemoteEyes` keep Gemma's interface (`generate`, `generate_json`, `tool_calls`, `look`) on an OpenAI-compatible server (OpenAI, Groq, OpenRouter, Gemini's endpoint, LM Studio, Ollama) or Claude (official `anthropic` SDK, tools as `input_schema`). Local servers are asked not to "think" (`reasoning_effort: none`); a reply emptied by reasoning is asked again. Any failure falls back to Gemma. The app sends `provider_config` on every connect and change; `test_provider` powers the Test buttons.
- **Hearing** (`voice/stt.py`): Apple Speech (live) and Apple Dictation (live, honors Dictionary terms through `AnalysisContext`) run in the app. For Parakeet, Whisper (mlx-audio) and the cloud engines, the app records the utterance (`UtteranceRecorder`, 16 kHz WAV) next to Apple's live preview and asks the backend (`transcribe`); that text replaces the preview, or the preview stands if the engine fails. Measured: Parakeet TDT v3 ~50 ms per utterance warm.
- **Talking back** (`voice/tts.py`): Piper (ONNX, CPU, ~70 ms for 3 s of speech warm), Kokoro (mlx-audio), OpenAI, ElevenLabs, Gemini, Cartesia; `synthesize` returns a file the app plays; Apple's voice says it if the engine fails.
- **Dictionary and Snippets** (`Widgets/DictionaryStore.swift`): corrections run in the app on every transcript (final and live); terms go to engines that take a vocabulary; snippets expand inside anything Autm types (`Actions.type`) and on "insert / paste / type <trigger>".
- **Logs**: `<data>/logs/autm.log` (backend, 10 MB × 10) and `app.log` (app events, 5 MB × 5); `learn/review.py` reads them.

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

## Autopilot: long tasks on screen (`agent/autopilot.py`)

"Book an Uber to the airport", "order a phone case on Amazon", "open YouTube, search lo-fi and play it":
more steps than a rule or a three-round plan can carry, across pages that change. Autopilot works toward
the goal one action at a time, with vision and accessibility together:

1. **Observe.** The frontmost app's accessibility tree (every usable element with its frame), on-device OCR
   of the screen when the tree shows fewer than 25 things (web views, Electron, canvases), and a screenshot
   of the main screen (`get_screenshot` now returns its `frame` in points) with a numbered box on each of
   them: set-of-marks, drawn with Pillow, shrunk to 1280 px.
2. **Decide.** The screenshot, the numbered list (redacted, wrapped as `<screen>` data), the goal and what
   was done so far go to the Seeing model (Settings › Models: Gemma 4 on this Mac, or Claude / any OpenAI-
   compatible vision model); it answers with ONE JSON action (`prompts.AUTOPILOT_RULES`): click box N (or
   x, y), type (into box N, then Return), keys, scroll, open a URL, open an app, wait, ask you, done, fail.
   Without Screen Recording the writer gets the list alone.
3. **Guard.** Clicks on anything that buys, orders, books, pays, confirms or sends (`autopilot.FINAL` plus the
   shared risk words), risky keys, and Return after a message stop for your OK; text that looks like a
   secret is never typed unless you said it; a "no" ends the run.
4. **Act.** Through Autm's own controls (every action passes `SafetyGate`; typing is pinned to the app in
   front) or, by choice, through [computer-use-mcp](https://github.com/domdomegg/computer-use-mcp)
   (`agent/mcp_client.py`: a small stdio MCP client; `npx -y computer-use-mcp`; points are converted to its
   API space). URLs open in the browser you named, else the one in front, else your default.
5. **Check.** A 64×40 grey copy of the screen tells whether anything changed; the next turn is told, and
   repeats that change nothing are cut off.

Limits: 30 actions and 6 minutes (the task's time budget is extended for it). It's chosen directly for
goals (`autopilot.wants`: book / order / buy / reserve / add … to cart / get me a cab, or something to do
on a shopping, food, ride or travel site, or "autopilot: …"), and it takes over when a step of a chain or
of Laya's plan fails (never after you said no). The notch shows a checklist of the steps (`task_steps`).
Settings › Skills & Autopilot turns it off or switches the driver.

**Skill Store** (`store/catalog.yaml`, `learn/store.py`, Settings › Skill Store): ready-made workflows to add
instead of teaching your own. *Goals* (Book an Uber / Ola, compare ride prices, order on Amazon, add to the
Amazon cart, Flipkart deals, Swiggy, Zomato, Blinkit, YouTube, BookMyShow, unread email, directions) run
with Autopilot; *routines* (start my workday, deep focus, wind down, meeting mode) run their steps as a
chain. Adding one saves it as a skill (`origin: store:<id>`), so its triggers ("book an uber to {place}")
route at the top of the ladder; a missing `{param}` is asked for.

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
| `dictation.jsonl` | Dictation history (what was typed, what was heard, the app), as long as Settings › Dictation keeps it |
| `shelf/` | `shelf.json` (what's on the Shelf) and the copies it made |
| `settings.json` | Backend preferences (decision log, practice after teaching) |
| `logs/` | `autm.log` (backend) and `app.log` (app events: never transcripts, dictation or notification text) |

Logs go to the macOS unified log (`subsystem == "autm"`; `scripts/dev.sh logs`). Backend log lines pass through the redaction filter.

## File map

### Swift (`AUTM/`)

| Folder | What's there |
|---|---|
| `App/` | `AUTMApp`, `AppDelegate`: startup, debug flags, wiring; `StatusMenu`: the menu-bar item |
| `Settings/` | Settings window (`SettingsView`, `SettingsModel`, `SettingsWindow`): Swift shows it, the backend owns the data (`settings_action` → `settings_info`). Exceptions: the look of the notch (`Theme/Appearance.swift`: surface, notch or island, tab bar, layout, accent; keys `AUTMLook…`), the orb's palette (`AUTMAgentColor`) and Home's cards (`AUTMHomeCards`) are UI-only preferences in UserDefaults |
| `Notch/` | Notch panel and shape, state machine, task feed, confirm / ask views, queue |
| `Agents/` | The orb: `Orb.metal` (the shader), `BlobView` (frame clock, morphs, pointer lean), `BlobPoses` (state table: energy, churn, spin, radius, glow, alarm), `AgentStyle` (palettes), `BlobLife` (breath, drift), `BlobDevBoard` (preview). See [BRAND.md](BRAND.md) |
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
