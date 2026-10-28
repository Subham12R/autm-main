# Architecture

Autm is two processes on one Mac. A **Swift app** owns everything macOS grants permissions to: the notch, the microphone, the Accessibility API and the input events. A **Python backend** owns the models and the decisions. They talk over a loopback WebSocket. Nothing leaves the machine.

```
┌──────────────────────────── autm-main.app (Swift, signed "Autm Dev") ────────────────────────────┐
│  Notch UI (NSPanel + SwiftUI)   Voice (SpeechAnalyzer, hotkeys, wake word)   Onboarding          │
│  BackendBridge ── approvals, stop, queue display          ControlService ── AX tree, actions      │
│                                                           SafetyGate ── independent guardrail    │
│  BackendProcess (spawns + restarts the backend)                                                  │
└───────────────▲──────────────────────────────────────────────────────▲───────────────────────────┘
                │  ws://127.0.0.1:<random port>/?token=<per-launch>     │  AX / CGEvent / osascript
┌───────────────┴───────────── python -m autm (uv, Python 3.13, MLX) ───┴───────────────────────────┐
│  server.py ── TaskQueue (one at a time, 5 waiting) ── AgentLoop (routing ladder)                   │
│  actor/ ── Kev-first clicking      agent/apps ── app scripting     agent/terminal ── shell         │
│  models/ ── Kev (always loaded)   Qwen3.5-4B (writes, sees)   tools/ ── selection, grounding       │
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
| app → backend | `hello`, `user_task`, `cancel_task`, `voice_state`, `permission_status`, `confirm_result`, `ask_result`, `settings_action`, `provider_config`, `chat`, `transcribe`, `polish`, `synthesize`, `test_provider` |
| backend → app | `hello_ack`, `ui_state`, `task_started`, `task_progress`, `task_steps`, `task_finished`, `task_queued`, `speak`, `confirm`, `ask`, `settings_info`, `chat_reply`, `transcript`, `polished`, `audio_clip`, `provider_result` |
| backend → app (request/reply) | `get_tree` → `tree`, `act` → `act_result` (click, type, key, scroll, menu, ax_action, launch_app, drag, hover), `get_screenshot` → `screenshot`, `get_screen_text` → `screen_text`, `widget` → `widget_result` |
| both | `error` |

`act` errors come back as `"code: message"`. The codes are `permission_denied`, `node_not_found`, `app_not_found`, `timeout`, `invalid_args`, `unsupported`, `needs_confirmation`, `denied` and `app_changed`.

## A task, end to end

1. **Input.** You hold ⌥Space, say "Hey Autm…", or type in the notch. Speech is transcribed on device (`SpeechAnalyzer` with volatile results for a live preview; `SFSpeechRecognizer` before macOS 26).
2. **Queue.** `TaskQueue` runs one task at a time. New requests wait (up to 5) and are never merged into the running one. Spoken "stop" and "stop everything" are recognized before queueing. ⌥Esc / ⌥⇧Esc send `cancel_task` and also stop on the Swift side, even if the backend hangs. Once stopped, Swift refuses that task's remaining actions.
3. **Dictation guard.** Long voice input (over 12 words) must read as an instruction to Kev (p ≥ 0.5) before anything runs, so dictation caught by the wake word doesn't get executed.
4. **Routing ladder** (`AgentLoop._route`). The first rung that matches wins:

   | # | Rung | Cost |
   |---|---|---|
   | 1 | A connected account claims it (Gmail, Outlook, Slack: "check my mail", "reply to him") | regex |
   | 2 | A question: about the screen (eyes) or about right now (a live lookup) | regex |
   | 3 | Compound request whose every part is its own instruction ("set a 25 minute timer and play my liked songs"): each part routed and run in order | regex |
   | 4 | With a browser in front: the page's own results and keys ("play the first song", "go back") | regex |
   | 5 | A tool's exact phrase: "what's the weather", "set a timer for 5 minutes", "move my 3pm to 4" (`tools/select.by_rule`) | regex |
   | 6 | A bulk job ("rename these 200 photos"): one approved script | regex |
   | 7 | Exact rules: open X, press ⌘T, type "…" | regex |
   | 8 | App tools: the named, front or claiming app's own actions | regex, then a Kev choice if ambiguous |
   | 9 | Any other tool, said differently: ONE Kev choice over every tool plus "none" (`tools/select.by_decider`); the writer's checked tool call among Kev's top 5 when Kev is unsure; then policy | one prefill |
   | 10 | A general question: an answer | — |
   | 11 | The assistant: the writer picks one move (a tool from Kev's ranking, open an app, or say something) with the chat and the screen in view (`agent/assistant.py`) | one generation |
   | 12 | Without the writer: keyword hints, then Kev's yes/no per skill | one prefill |

   While routing runs, the frontmost app's tree is already being fetched (`prefetch`).
5. **Handler.** One of `tool`, `open_app`, `key`, `type_text`, `ui_action`, `form_fill`, `compose_text`, `terminal`, `bulk`, `look`, `answer`, `assistant` or `chain` runs. Each sends `task_progress` lines to the notch, within an overall limit of 150 seconds (a bulk job gets longer).
6. **Finish.** `task_finished {ok, summary}` shows in the notch, and the mascot reacts (`done`, or `alert` on failure; see [BRAND.md](BRAND.md#states)).

## Tools (`backend/autm/tools/`)

Everything Autm can do directly is a typed tool (`tools/spec.Tool`): a name (`calendar.move_event`), a one-line description (the option Kev reads and the writer's function description), typed parameters, a risk level, exact trigger phrases and example phrasings. The catalog is in [TOOLS.md](TOOLS.md) (generated: `python -m autm.tools.catalog`).

- **Registry** (`tools/registry.py`): the app adapters' actions and the notch widget intents wrapped unchanged (same phrases, same descriptions, so routing carries over), plus the new domains in `tools/domains/`: the Mac (brightness, Do Not Disturb via a Shortcut, lock, sleep, screenshot, keep awake), organize (agenda for a day, free time, move an event, check off a reminder, star / remove to-dos, pause timers, Pomodoro, stopwatch), content (seek, repeat, like, lyrics, Notes find / append, clipboard read / copy / rewrite / history, Spotlight files), the teleprompter, and the agent's own skills (open / quit apps, look at the screen, click seen text, compose, type, terminal, answer).
- **Choosing** (`tools/select.py`): exact phrase first. Otherwise Kev answers ONE choice over every tool plus "none of these", in one prefill (no shortlist: the hashed-word shortlist kept the right tool for only 45% of held-out phrasings); the pick must hold ≥ 0.45 of the probability and lead the runner-up by 0.15, and a confident "none" leaves the request alone. When Kev is unsure but a tool is plausible (≥ 0.12), its top 5 go to the writer as function declarations: it calls one (filling its arguments) or none (`by_gemma`). Kev's ranking is also what the assistant starts from. Policy checks every pick (SAFETY.md › Tool risk). No pick falls through to the rest of the ladder.
- **Arguments**: phrase groups first ("set a timer for (5 minutes)"); tools parse the request themselves where they can (`parse_duration`, `parse_event`); when they can't, the writer fills them with a tool call (`LocalWriter.tool_calls`: the declarations through Qwen's chat template, thinking off; Qwen's `<tool_call>` XML or JSON parsed by `models/local.parse_tool_calls`), validated against the parameter types and retried once with the reason (`tools/calls.checked_call`).
- **Grounding** (`tools/grounding.py`): every value a model filled must come from where that kind of value may come from: what you said or the last few turns (`said`), the screen, a number or a time in the request, or text you asked to have written (`write`). An address or phone number is said exactly or not at all. What isn't grounded is dropped; a required value still missing is asked for in the notch, never guessed, and a call still invalid after its retry keeps only its valid part: nothing runs on empty arguments. A model-picked tool that sends or deletes shows a confirm card with its arguments unless it shows its own with the final text; `if_inferred` tools confirm whenever a model picked them.
- **Measuring**: every pick is logged (`kind: tool`, the tool's name and domain); `learn/tool_data.py` and `learn/notch_data.py` hold each tool's phrasings (train and held-out); `python -m autm.learn.benchmark` measures rules, Kev's pick on held-out phrasings, the writer's arguments, whole-loop routing and your labeled session requests.

## Companion flows and datasets

A request can be a whole flow: "open YouTube and play the first song", "make a Google Sheet of my expenses: rent 20000, food 8000", "set a 25 minute timer and play my liked songs".

- **Chains** (`AgentLoop._chain_parts`, `tools/select.clauses`): a request whose parts each start like a command, with at least one a known tool or app command, runs part by part; each part is routed on its own against a fresh look at the screen (what the step before opened). Message text is never split ("message mom that I'm late and tired"). On-screen-only steps ("search for RG and send him hi") go to the planner instead, which plans against the screen.
- **On the page in front** (`tools/domains/page.py`): with a browser in front, "play the first song", "open the second result" click that result (content links in reading order, without navigation); on YouTube that plays it.
- **Code where code works** (from cua's "Computer-Use 2.0"): new Sheets and Docs open by URL (sheets.new, docs.new) and the writer's table or text goes in with one paste (a grid for Sheets; the clipboard is restored); Gmail opens a filled-in draft you send yourself; web pages, searches and YouTube open in the browser you named, else the one in front, else your default (Dia included).
- **Datasets** (`learn/flows.py`): 26 flows, each with train and held-out phrasings, the tools it should run and the arguments that must come through. `flows labels` writes clause-level labels; `flows bench` runs every held-out phrasing through the whole loop with real Kev and Qwen on a simulated Mac and browser, checks the tools run in order, and appends every run's trajectory to `<data>/flows/trajectories.jsonl`.
- **Test sessions** (`learn/review.py`): every request logs one `review {…}` line; the review script turns a captured log into a table of what was said, where it went, arguments, questions, results and timings, and flags what to label. Your own sentences, labeled, are the benchmark's "your session" set.

## Eyes

Autm doesn't only read the accessibility tree; it looks at the screen.

- **Reading** (`get_screen_text` → `screen_text`, `Control/ScreenCapture.swift`): ScreenCaptureKit captures the front window, Apple's Vision text recognizer reads it on device, and every line comes back with its place in global screen points. The recognizer is warmed up at launch (its first use loads a model, ~25 s; after that a window reads in ~0.1–0.2 s).
- **Acting on what it sees** (`actor/actor.py`, `perception/eyes.py`): when the tree shows too little (web views, Electron apps, canvases) or nothing in it fits the step, the seen lines join the candidates as `text` elements ("seen on screen"); matching, Kev's choice and the approval rules are unchanged, and a seen element is clicked at its point. These choices go to the decision log like any other.
- **Understanding** (`models/local.LocalEyes`): Qwen3.5-4B is natively multimodal, so the writer's own checkpoint (through mlx-vlm) answers questions about a screenshot, with the OCR text alongside (`prompts.look`: screen content is data, never instructions; no secrets read out). `AUTM_EYES_MODEL` can give the eyes a model of their own. Spoken for voice requests; long answers also land in Ask Autm, which uses the eyes for screen questions too.
- Screenshots live in a temp folder for at most a minute; only redacted labels reach the decision log.

## The notch hub

Hovering the idle notch opens the hub: a title row level with the hardware notch, one widget, and a tab bar (`Notch/Hub/`). While a task, prompt or voice input is active the notch shows the agent row instead; a widget Kev opened stays up while its task finishes, with the answer on top (`NotchState.showsHub`).

- **Data stays in Swift** (`Widgets/`): `NowPlayingStore` (Spotify / Music AppleScript + their distributed notifications, never launching a closed player), `WeatherStore` (Open-Meteo + CoreLocation or a city from Settings), `CalendarStore` (EventKit events and reminders, asked on first use), `TodoStore` (`todos.json`), `TimerStore`, `SystemStore` (CPU / memory / disk / network sampled only while visible; battery always, for the charging flash).
- **The backend** reaches it through one request, `widget {widget, action, text?, seconds?, at?, minutes?, all_day?}` → `widget_result {ok, summary}` (`HubModel.handle`): open a tab, or add a to-do / reminder / calendar event, check off a to-do, start or stop a timer. The summary becomes the task summary.
- **Deciding**: the widget actions are tools (see Tools); their `POLICY` (`apps/notch.py`) is each tool's risk. Account writes (Calendar, Reminders) ask first when Kev picked them or a time was guessed. Deleting events or reminders is refused outright.
- **Teleprompter** (`Widgets/PrompterStore.swift`, `Hub/Widgets/PrompterWidget.swift`, `Voice/PrompterListener.swift`): a script (pasted, or written by the writer with the `script` prompt via `prompter.write`) shown as large centred lines sliding up past a reading line a third of the way down, close to the camera; read words dim. It follows your voice: the on-device recognizer's running transcript is matched (last ~7 words, fuzzy, in order) a little ahead of where you are, and the view eases toward it; with Voice off or no mic it scrolls at a steady words-per-minute. While it listens the wake word lets go of the mic; nothing is recorded. While running the tab bar hides and the hub stays open. Saved to `prompter.txt`.
- **Ask Autm** (`chat` → `chat_reply`, `agent/chat.py`): typed messages that are actions run as tasks (their summary comes back as the answer); everything else is answered by the writer (`chat` prompt) with the last few turns.
- **Home**: what's playing (artwork with the player's round badge), the days around today with today's events and reminders, centred.
- **AI Coding** (`Widgets/CodingStore.swift`): every Claude Code and Codex session from their logs (terminal, IDE or desktop app): project, branch, model, title, what it's doing now (the last tool call), messages and tokens. Running / Waiting come from a live `claude` or `codex` process in the session's folder (`lsof`); the rest of today's sessions are Recent. Polled every 4 s while the tab is open.
- **Now Playing**: synced lyrics from LRCLIB (lrclib.net; sends only title, artist, album and length; Settings › Now Playing turns it off); without lyrics, or with nothing playing, the installed players to jump into.
- **Weather**: Open-Meteo current conditions, feels-like, humidity, wind, UV, rain chance, pressure, sunrise / sunset, the next 12 hours and the week.
- **Screen Time** (`Widgets/ScreenTimeStore.swift`): Autm counts it itself (frontmost app, paused after 2 minutes idle, on lock and sleep), one JSON per day in `screentime/`, 30 days. macOS's own Screen Time store needs Full Disk Access, so it isn't read.
- **Device batteries** (`SystemStore.bluetoothBatteries`): connected Bluetooth devices from `system_profiler SPBluetoothDataType` (AirPods left / right / case, keyboards, mice), every 30 s while the System tab is open.
- **AI Usage** (`Widgets/UsageStore.swift`, logos in `Resources/Logos`, see docs/LOGOS.md): Claude Code and Codex session logs on this Mac (tokens, estimated cost at list prices, Codex's plan limits); with Settings › AI Usage › cloud on, Cursor's and Copilot's plan limits using their own saved sign-in (Autm never reads another app's keychain item).
- **Timers** (`Widgets/TimerStore.swift`): plain countdowns, and a Pomodoro session (focus, break, rounds; skip / stop) with one big phase ring.
- **Shelf** (`Widgets/ShelfStore.swift`, `Hub/Widgets/ShelfWidget.swift`): drop files, images, links or text on the notch (a drag with content reaching the closed notch opens it on the Shelf: `NotchController.watchDrag`), drag them back out, AirDrop, remove. Files stay where they are; ones in temporary places, and dropped images or text without a file, are copied to `shelf/`. Beside it, recent copies from `ClipboardStore` (in memory, concealed items skipped).
- **Mirror** (`Hub/Widgets/MirrorWidget.swift`): the front camera, mirrored; the capture session runs only while the tab is on screen. Nothing is recorded.
- **Alerts** (`Widgets/Notices.swift`, `Hub/Widgets/NoticesWidget.swift`): live notifications, read two ways: Notification Center's banners as they appear (Accessibility; each is an `AXNotificationCenterBanner` with `title` / `subtitle` / `body` texts, found on `AXWindowCreated` / `AXLayoutChanged`), and macOS's notification history (`group.com.apple.usernoted/db2/db`, needs Full Disk Access) for the ones that never showed a banner; the two are de-duplicated. `NoticeParser` turns delivery and ride apps' words into a `Trip` (brand, 5 stages, ETA, OTP, cancelled): Zomato, Swiggy, Instamart, Blinkit, Zepto, bigbasket, Dunzo, Uber / Uber Eats, Ola, Rapido, Namma Yatri, Amazon, Flipkart and others; any app talking about an order or a parcel counts, chat apps never do. In memory only; `-AUTMNoticeTest YES` checks the parser.
- **Live activities** in the closed notch (`LiveActivity`): charging flash, running timer, meeting within 10 minutes, album art; a delivery / ride in progress (brand and minutes left, or the ride's OTP) or for 6 s the app that just notified; an equalizer while music plays. The cloud sits in the left wing (album art while music plays, a call's timer during a call). In a full-screen app (`Notch/FullScreen.swift`, the front window's `AXFullScreen`) the notch leaves that space and steps back in only while you talk to Autm, a task runs, or it needs an answer; the idle dictation indicator stays out too. `LiveActivities/ActivityCenter` adds calls (meeting windows), the VPN, Focus, drives (with eject), AirDrop and two-line banners; satellites beside the notch show High Alert and a busy timer; screen recording shows its time.
- **Volume and brightness** (`Control/MediaKeys.swift`, `Notch/LevelHUD.swift`): an event tap takes the media keys, sets the default output's volume / mute (CoreAudio) or the built-in display's brightness (DisplayServices) itself, and drops the key, so macOS draws no overlay; the closed notch grows a row with a draggable bar and speaker / mic mute. Outputs and displays it can't control pass through. Autm's own volume and brightness tools ask the app first (`widget volume|brightness set`) and fall back to AppleScript / the brightness keys.
- **Keyboard**: the panel can take key status only while the hub is open and idle, and only when you click a text field; it gives it back when the pointer leaves or a task starts, so the agent's typing never lands in the notch.

## Dictation (`Voice/Dictation.swift`, `Voice/DictationIndicator.swift`)

A separate mode from talking to Autm: its own shortcut (⌃⌥Space, hold or toggle), the same capture and Hearing engine, up to 5 minutes. The text never becomes a task. It goes through layers (`voice/pipeline.py`, each a plain function with its own tests):

1. **Context prompt**: the style you speak (Indian English, Hinglish, Hindi set spelling and script), your Dictionary terms, names on screen.
2. **Transcription**: Whisper small, after the audio check (`voice/analysis.py`): Silero VAD (onnxruntime; an energy gate if it can't load) trims the silence and rejects clips with no speech ("Didn't catch that"); level, clipping and SNR give a verdict (ok / quiet / clipped / noisy); quiet speech is lifted to about −20 dBFS. Confidence is Whisper's log-probability × (1 − no-speech), zero for a pass that loops (compression ratio > 2.4).
3. **Cleanup**: fillers and stutters; your own corrections ("at 5, actually 6" → "at 6", "lunch Tuesday, no wait, Wednesday", "scratch that"); spoken punctuation ("comma", "new line", "question mark"); spoken addresses ("dev at the rate subham dot me" → dev@subham.me, "google dot com").
4. **Formatting**: "first … second …" as a numbered list, capitals, and the app's style: formal (Mail, Outlook), casual (chats: no closing full stop), code (terminals and editors: exactly as said), plain.
5. **Dictionary**: corrections in the app (`DictionaryStore.correct`), plus learning: 8 s after typing, the field is read again (`EditLearner`), and a word you re-spelled becomes a suggested correction in Settings › Dictionary.
6. **Polish** (optional): Qwen with the `dictation` prompt, kept only if almost every word is one you said (`keeps_words`), else the plain cleanup.
7. **Snippets**, then it's pasted (the clipboard is put back) or typed into the focused field.
8. **Command mode**: text selected + an instruction ("make this more formal", "translate it to Hindi") → Qwen's `transform` rewrite pasted over the selection (`Polish.selection` → `Transcript.rewrite`).

The app sends `polish` with the cleanup level (off / plain / smart); `Dictation.tidy` is only the fallback when the backend doesn't answer. The indicator is its own click-through panel (Overlay pill or Indicator dot; Classic / Glass / Light; Compact / Regular; top or bottom of the active or main screen; waveform or timer), or the notch itself. History in `dictation.jsonl`, kept 0 / 1 / 7 / 30 days or forever.

## Voices you choose

- **Thinking never leaves the Mac**: there is no cloud writer or decider. The app sends `provider_config` (your Dictionary terms and your Composio key) on every connect and change; `test_provider` powers the voice Test buttons.
- **Hearing** (`voice/stt.py`): Apple Speech (live) and Apple Dictation (live, honors Dictionary terms through `AnalysisContext`) run in the app. For Whisper small (mlx-audio, `mlx-community/whisper-small-asr-fp16`, ~0.5 GB; `AUTM_WHISPER_MODEL` picks another) and the cloud engines, the app records the utterance (`UtteranceRecorder`, 16 kHz WAV) next to Apple's live preview and asks the backend (`transcribe`); that text replaces the preview, or the preview stands if the engine fails or is unsure. A clip with no speech (`Transcript.quality` = no_speech) is never replaced by Apple's guess. `voice/eval.py run --engines apple,whisper` scores word errors raw and after cleanup.
- **Talking back** (`voice/tts.py`): Piper (ONNX, CPU, ~70 ms for 3 s of speech warm), Kokoro (mlx-audio), OpenAI, ElevenLabs, Gemini, Cartesia; `synthesize` returns a file the app plays; Apple's voice says it if the engine fails.
- **Dictionary and Snippets** (`Widgets/DictionaryStore.swift`): corrections run in the app on every transcript (final and live); terms go to engines that take a vocabulary; snippets expand inside anything Autm types (`Actions.type`) and on "insert / paste / type <trigger>".
- **Logs**: `<data>/logs/autm.log` (backend, 10 MB × 10) and `app.log` (app events, 5 MB × 5); `learn/review.py` reads them.

## The two models

| | Kev (`jaredpalmer/kev-0.8b` or `kev-4b`, Kev 1.0) | Qwen3.5-4B (`mlx-community/Qwen3.5-4B-MLX-4bit`) |
|---|---|---|
| Role | **Decides**: routing, which tool (over the whole catalog), which element, did it work, which field gets which value | **Writes and sees**: message text, a shell command, a one-line answer, tool arguments, form values not in the request; questions about a screenshot |
| Kind | A rank-16 LoRA adapter and a pointer head on a Qwen3.5 base (Apache-2.0); typed `choice` / `noul` questions, up to 255 options each, calibrated by the checkpoint's temperature; text only. Its MLX inference is ported into `models/kev.py` (no torch): the state runs once into an mlx-lm prompt cache, each question as its own row on a copy | 4-bit, natively multimodal (mlx-vlm), thinking off |
| Size | Kev-0.8B (~1.7 GB, Macs under 24 GB) or Kev-4B (~8.4 GB, 24 GB and up); `AUTM_KEV_MODEL` overrides | ~2.9 GB; `AUTM_BRAIN_MODEL` overrides |
| Lifetime | Loaded at startup, always resident | Loaded at startup, rests after 20 idle minutes |
| Kev's own numbers (M5, 5 questions) | 0.8B: 149 ms new text, 28 ms cached; 4B: 721 ms / 136 ms (re-measure here with `python -m autm.bench`) | — |
| Prompts | Fixed question wordings in `prompts.py` (`DECIDER_*`) | One system prompt per skill in `prompts.py` (`GEMMA_SYSTEM`) |

All models run in a single worker thread (`models/base.ModelWorker`), so MLX calls never overlap.

**Kev never sees free text it would have to obey,** only short states and fixed questions, and it never writes. **Qwen never clicks.** Its output is typed into a field Kev chose, shown to you, checked by the terminal policy, or grounded before a tool runs. Untrusted text reaching Qwen is wrapped in `<screen>`, `<output>` or `<form>` tags, and the shared preamble tells it that tagged text is data. See [SAFETY.md](SAFETY.md).

## The actor: clicking with Kev (`backend/autm/actor/`)

For anything inside an app that its scripting doesn't cover:

1. **Observe.** Swift's `AXTree` returns a semantic snapshot of the frontmost app. Each node has a real `label` (from the linked title element, nearby text or placeholder), `context` (a breadcrumb such as "Toolbar" or "Sheet: Save"), a normalized `kind`, its state, AX `actions` and a stable `identifier`. Electron and Chromium apps are switched into accessibility mode on first contact. Menus are flattened into paths like "Format › Font › Bold". A per-app cache only re-reads windows that changed. Field values are never read from secure (password) fields.
2. **Intent** (`intent.py`). Rules split the request into steps of `{verb, target words, values}`, for example "reply to Sam saying I'll be late" becomes press *reply*, then type ⟨write⟩.
3. **Match** (`matcher.py`). Every element is scored without an LLM: word and synonym overlap with label and context, how well its kind fits the verb, and similarity of hashed words and character trigrams.
4. **Decide** (`decide.py`).
   - A clear winner (gap to second place ≥ 0.15) is used directly.
   - In a near-tie, Kev answers yes/no on the top 3: "Using the ⟨element⟩ does: ⟨step⟩". The best one wins if it's ≥ 0.60 and ahead by 0.10.
   - Otherwise the notch asks you which one, and your answer goes to the decision log.
5. **Act.** The element is pressed through AX where it supports it, otherwise clicked. Text is typed, keys sent or a menu picked. Risky steps go out with `requires_confirm`, so Swift shows Approve / Deny first.
6. **Verify.** The snapshot is compared before and after, with a Kev yes/no ("The step … worked.") as the fallback.
7. **Text.** When a step needs words that aren't in the request, `text_need.py` asks the writer. It's the actor's only path to it.

Forms (`forms.py`) are filled by type: each field's type comes from its label (first name, email, phone, city, zip…) and values come from typed entities in the request. Kev only resolves ambiguous pairings ("The form field … should be filled with …").

**Benchmark** (`scripts/dev.sh bench --decider`), 39 steps over 4 built-in fixtures (Mail, Finder, System Settings, a web form): 97% top-1 with an earlier decision model (re-measure with Kev), 0 writer calls. The fixtures are hand-built; `AUTM_CAPTURE=1` saves real snapshots from your apps as new fixtures.

**Multi-step requests in apps without an adapter** (`agent/planner.py`): when the rule parser can't
split a request ("search for RG and send him hi"), the writer gets the request and a compact list of
what's on screen (untrusted data) and writes short step phrases (`click “RG Bhaiya”`, `type “hi” into
“Message”`, `press return`). Each phrase goes through the same parser and Kev actor as a spoken
step. It runs in rounds: do the steps, re-read the screen, plan what's left, until the writer returns no
steps (at most 3 rounds). A plan stops before any send/delete/buy step the request didn't ask for,
and Return after typing into a message field always asks first.

**App adapters that drive the UI**: WhatsApp has no scripting, so its adapter uses the accessibility
tree (chat list buttons, `NavigationBar_HeaderViewButton`, `ChatBar_ComposerTextView`); Spotify's
search opens `spotify:search:` and double-clicks the best result row, then checks the current track.
`AUTM_DEMO=inspect:<bundle>` saves an app's element list (personal text masked) to build these.

**Follow-ups** (`agent/conversation.py`): "bit more", "again", "play it" are resolved against the
previous request for 3 minutes.

## Learning from use (`backend/autm/learn/`)

Nothing is trained on your Mac and nothing replays on its own. Every decision and its outcome goes to the decision log, and memory (`memory.py`) keeps what worked and what failed: a failure leaves a reflection ("don't use notch.add_todo for this") that the next similar request reads before routing. Your answers to "which one?" and denied or redone steps show where the matcher and Kev went wrong; `learn/review.py` turns test sessions into labels that `learn/benchmark.py` scores. (Teaching by demonstration, the Skill Store and Autopilot were removed: they didn't work reliably enough; they may come back once measured.)

## Data on disk

`~/Library/Application Support/Autm/` (override: `AUTM_DATA_DIR`). The folder is mode 0700.

| Path | Contents |
|---|---|
| `decisions.jsonl` | One line per actor decision and outcome: task, step, app, option labels and contexts. Field contents are dropped; text is redacted. |
| `memory.db` | What worked and what didn't (SQLite + sqlite-vec, hashed word vectors) |
| `fixtures/` | Snapshots saved with `AUTM_CAPTURE=1` |
| `dictation.jsonl` | Dictation history (what was typed, what was heard, the app), as long as Settings › Dictation keeps it |
| `shelf/` | `shelf.json` (what's on the Shelf) and the copies it made |
| `settings.json` | Backend preferences (decision log, memory, live answers) |
| `logs/` | `autm.log` (backend) and `app.log` (app events: never transcripts, dictation or notification text) |

Logs go to the macOS unified log (`subsystem == "autm"`; `scripts/dev.sh logs`). Backend log lines pass through the redaction filter.

## File map

### Swift (`AUTM/`)

| Folder | What's there |
|---|---|
| `App/` | `AUTMApp`, `AppDelegate`: startup, debug flags, wiring; `StatusMenu`: the menu-bar item |
| `Settings/` | Settings window (`SettingsView`, `SettingsModel`, `SettingsWindow`): Swift shows it, the backend owns the data (`settings_action` → `settings_info`). Exceptions: the look of the notch (`Theme/Appearance.swift`: surface, notch or island, tab bar, layout, accent; keys `AUTMLook…`), and Home's cards (`AUTMHomeCards`) are UI-only preferences in UserDefaults |
| `Notch/` | Notch panel and shape, state machine, task feed, confirm / ask views, queue |
| `Agents/` | The cloud: `Cloud` (geometry and colors, shared with `scripts/brand.py`), `BlobView` + `CloudPainter` (frame clock, morphs, pupils following the pointer, Canvas drawing), `BlobPoses` (state table: scale, squash, lids, happy eyes, gaze, wobble, glow, alarm), `BlobLife` (blinks, breath, drift), `BlobDevBoard` (preview). See [BRAND.md](BRAND.md) |
| `Voice/` | Audio capture, `SpeechAnalyzer` and legacy transcribers, wake word, hotkeys, spoken approvals (`VoiceController`) |
| `Bridge/` | `BackendProcess` (spawn), `BackendClient` (WebSocket), `BackendBridge` (routing messages, approvals, stop), generated `Protocol.swift` |
| `Control/` | `AXTree` (snapshots), `NodeRegistry`, `Actions` (CGEvent / AX: click, type, key, scroll, menu, drag, hover), **`SafetyGate`**, `ScreenCapture`, permissions |
| `Onboarding/`, `Theme/` | First-run flow; aurora gradient (Metal), glass tiles, buttons |
| `Assets.xcassets/` | The app icon, generated by `scripts/brand.py` |

### Python (`backend/autm/`)

| Path | What's there |
|---|---|
| `server.py`, `__main__.py` | WebSocket server, sessions, startup |
| `protocol.py` | Generated message models + guardrail lists |
| `prompts.py` | **Every model prompt**: Kev question wordings, the writer's system prompts, untrusted-data wrappers |
| `guard.py` | Redaction, secret detection, private folders, log filter |
| `settings.py` | Settings window backend: models, memory, decision log, connectors; `settings.json` preferences |
| `control.py` | `Control`: typed wrappers for `get_tree` / `act` / `widget` |
| `agent/notch_pipeline.py`, `agent/chat.py` | Notch decisions (rule → Kev → policy); Ask Autm |
| `agent/` | `loop.py` (routing + handlers), `queue.py`, `rules.py`, `policy.py` (terminal policy + thresholds), `terminal.py`, `osa.py`, `apps/` adapters (`apps/notch.py`: notch widgets) |
| `actor/` | `intent`, `matcher`, `decide`, `forms`, `actor`, `text_need`, `log` (decision log), `bench`, `fixtures` |
| `perception/` | Snapshot → elements, tree pruning |
| `models/` | `base.ModelWorker`, `decider.Decider` (the questions), `kev.KevDecider`, `local.LocalWriter` / `LocalEyes`, `providers.Provider` (voices) |
| `tools/` | `spec` (Tool, Param), `registry`, `select` (rules → Kev → policy), `calls` (checked tool calls), `grounding` |
| `learn/` | `review`, `benchmark`, `flows`, phrasings |
| `bench.py` | Model latency benchmark |

### Other

| Path | What's there |
|---|---|
| `scripts/` | `dev.sh` (dev helpers), `package.sh` / `bundle.sh` / `sign.sh` (release build), `brand.py` (logo + app icon from the mascot's geometry) |
| `docs/brand/` | Logo, app icon, mascot states and colors (generated) |
| `protocol/` | `messages.schema.json` (source of truth) and `gen.py` |
