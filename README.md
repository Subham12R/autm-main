<div align="center">
  <img src="docs/brand/banner.png" alt="Autm: Automate your workflow from your notch! The notch with the orb in its wing, and the orb in every palette rising below" width="100%" />

  <br />
  <br />

  <h1><img src="docs/brand/autm-app-icon.png" height="44" align="absmiddle" /> Autm</h1>

  <p><strong>An on-device Mac agent that lives in your notch.</strong></p>

  <p>
    <img src="https://img.shields.io/badge/macOS-14.6%2B-18181b?style=flat-square&logo=apple&logoColor=white" alt="macOS 14.6+" />
    <img src="https://img.shields.io/badge/Apple%20silicon-required-18181b?style=flat-square" alt="Apple silicon" />
    <img src="https://img.shields.io/badge/runs-100%25%20on--device-18181b?style=flat-square" alt="Runs 100% on device" />
    <img src="https://img.shields.io/badge/Swift%20%2B%20Python-MLX-18181b?style=flat-square&logo=swift&logoColor=white" alt="Swift + Python on MLX" />
  </p>
</div>

Say **"Hey Autm, …"** or hold **⌥Space** and speak (or type), and Autm works inside your apps for you. It clicks, types, fills forms, runs safe terminal commands, and controls Spotify and other apps, while a living orb in the notch shows what it's doing: it swells as you talk, pulses as it speaks and leans toward your pointer.

Everything runs on your Mac: Apple's on-device speech recognition, a 9B zero-shot decision model (**Clef-flash**, 4-bit) and a small sentence encoder that drive the mouse and keyboard, and a small language model (**Gemma 4 E2B**) used only when new words have to be written. **No audio, screenshots or screen contents leave the machine.** Spoken questions about right now (exchange rates, crypto prices, news) send only the question's text to a public rates or search service; turn off **Live answers** in Settings to keep those on the Mac too.

> [!NOTE]
> Working prototype. See [Architecture](docs/ARCHITECTURE.md) for how it fits together, [Safety](docs/SAFETY.md) for the guardrails and [Brand](docs/BRAND.md) for the orb, the app icon and the logo.

---

## <img src="https://api.iconify.design/lucide/lightbulb.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> The idea

Computer-use agents usually send your screen to a big model in the cloud and let it drive. Autm takes the opposite approach: **small models, each doing one job, entirely on your Mac**, with you in the loop for anything that matters.

### 1️⃣ Clef decides *(the hands)*
Clef-flash, a 9B decision model (4-bit), zero-shot: nothing is fine-tuned. It reads the app's Accessibility tree (and a screenshot when one helps) and answers short, fixed questions with calibrated probabilities: which tool, which route, which element, did it work, which field gets which value. A small sentence encoder (all-MiniLM-L6-v2) shortlists the closest tools and recalls past tasks.

> ~0.6 s for a 12-tool choice · always loaded (~7 GB peak) · never writes text, never sees free text it would have to obey

### 2️⃣ Gemma writes *(the words)*
A 2B instruction-tuned model (4-bit) that only writes: a message, a shell command, a one-line answer. **Gemma never clicks.** Its output is typed into a field Clef chose, shown to you, or checked by the terminal policy.

> Loads when needed · unloads after 5 idle minutes · untrusted text arrives wrapped in tags, as data

### 3️⃣ You approve *(the guardrails)*
Risky steps (Send, Delete, Buy, Submit…, ⌘↩, typing into password fields) always stop for **Approve / Deny** in the notch. Click, or just say "approve" or "no". A separate Swift `SafetyGate` checks every action again, independently of the backend.

> ⌥Esc stops the current task immediately, even if the backend hangs

---

## <img src="https://api.iconify.design/lucide/layout-template.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Architecture

Two processes on one Mac: a **Swift app** that owns everything macOS grants permissions to, and a **Python backend** that owns the models and the decisions. They talk over a loopback WebSocket with a per-launch token.

```mermaid
flowchart LR
    classDef default fill:#18181b,stroke:#3f3f46,stroke-width:1px,color:#e4e4e7
    classDef you fill:#f4f4f5,stroke:#a1a1aa,stroke-width:2px,color:#18181b,font-weight:bold
    classDef swift fill:#27272a,stroke:#f97316,stroke-width:2px,color:#fafafa
    classDef py fill:#27272a,stroke:#3b82f6,stroke-width:2px,color:#fafafa
    classDef model fill:#0f172a,stroke:#22d3ee,stroke-width:2px,color:#ecfeff,font-weight:bold
    classDef guard fill:#450a0a,stroke:#f87171,stroke-width:2px,color:#fff,font-weight:bold
    classDef apps fill:#052e16,stroke:#4ade80,stroke-width:2px,color:#f0fdf4

    You(("You<br/>voice · ⌥Space · typing")):::you

    subgraph App["autm-main.app · Swift"]
        Voice["Voice<br/>SpeechAnalyzer · wake word"]:::swift
        Notch["Notch UI<br/>orb · approvals · hub"]:::swift
        Bridge{"BackendBridge"}:::swift
        Gate["SafetyGate<br/>independent guardrail"]:::guard
        Control["ControlService<br/>AX tree · CGEvent · osascript"]:::swift
    end

    subgraph Backend["python -m autm · MLX"]
        Queue["TaskQueue<br/>one at a time · 5 waiting"]:::py
        Loop{"AgentLoop<br/>routing ladder"}:::py
        Clef[["Clef-flash · 9B<br/>decides and clicks"]]:::model
        Gemma[["Gemma 4 E2B<br/>writes text"]]:::model
        Learn["learn/<br/>teach · benchmark"]:::py
    end

    Apps[("Your apps<br/>Spotify · WhatsApp · Safari · …")]:::apps

    You --> Voice --> Bridge
    You -.-> Notch
    Bridge <-->|"ws://127.0.0.1 · token"| Queue
    Queue --> Loop
    Loop --> Clef
    Loop --> Gemma
    Loop --> Learn
    Loop -->|act| Bridge
    Bridge --> Gate --> Control --> Apps
    Gate -.->|risky step| Notch

    linkStyle default stroke:#71717a,stroke-width:2px,fill:none
    style App fill:#0c0c0f,stroke:#f97316,stroke-width:1px,color:#fafafa
    style Backend fill:#0c0c0f,stroke:#3b82f6,stroke-width:1px,color:#fafafa
```

A request climbs a **routing ladder** (exact rules → app tools → taught skills → Clef), so most requests never touch a language model. The details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## <img src="https://api.iconify.design/lucide/sparkles.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Features

| Feature | Description |
| :--- | :--- |
| **<img src="https://api.iconify.design/lucide/mic.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Voice first** | Push-to-talk on ⌥Space or an opt-in "Hey Autm" wake word, transcribed on device. Other audio dims while you talk. |
| **<img src="https://api.iconify.design/lucide/mouse-pointer-click.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Works inside apps** | Clef clicks through any app's Accessibility tree and checks that each step worked. Spotify, Music, Safari, Notes and WhatsApp also have their own scripted adapters. |
| **<img src="https://api.iconify.design/lucide/graduation-cap.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Learns by watching** | Say "learn this", do it once, say "done". Autm writes the flow down as a skill; saying its trigger phrase runs it. |
| **<img src="https://api.iconify.design/lucide/navigation.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Autopilot** | Long tasks on screen ("book an Uber to the airport", "order a phone case on Amazon"): it looks at the screen with numbered boxes on everything usable, reads the accessibility tree, and Clef picks one step at a time on your Mac (no fine-tuning: new sites and apps work as they are), with a checklist in the notch. Paying, ordering and booking wait for your OK. Optional [computer-use-mcp](https://github.com/domdomegg/computer-use-mcp) driver. |
| **<img src="https://api.iconify.design/lucide/store.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Skill Store** | Ready-made workflows you add in one click: rides, shopping, food, YouTube, email, and routines like "start my workday". |
| **<img src="https://api.iconify.design/lucide/lock.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Lock screen** | What's playing (art, progress, back / play / next) and a running timer, while your Mac is locked. |
| **<img src="https://api.iconify.design/lucide/layout-dashboard.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> A notch hub** | Hover the notch for an editable Home of cards, weather, calendar, to-dos, timers and pomodoros, now playing with synced lyrics and Up Next, AI coding progress and usage, a teleprompter, screen time and batteries. Black, Dynamic Glass or Glass; the notch itself or a floating island. |
| **<img src="https://api.iconify.design/lucide/activity.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Live activities** | The closed notch shows what's going on: charging, a timer, a meeting about to start, a call, the song, a delivery or ride on its way, drives, the VPN, Focus, AirDrop, a screen recording, volume and brightness. |
| **<img src="https://api.iconify.design/lucide/inbox.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Shelf** | Drop files on the notch to keep them at hand, AirDrop them, zip them or convert them (JPEG, PNG, HEIC, PDF, MP4), with progress in the closed notch. |
| **<img src="https://api.iconify.design/lucide/shield-check.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Safe by default** | Approvals for risky steps, a read-only terminal policy, redaction of secrets in logs, a dictation guard, and an independent safety gate on the Swift side. |
| **<img src="https://api.iconify.design/lucide/orbit.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> A living orb** | A Metal nebula sphere that breathes, listens, speaks, thinks, cheers, alerts and sleeps, and leans toward your pointer. Eight palettes in Settings › Appearance. |
| **<img src="https://api.iconify.design/lucide/lock.svg?color=%2371717a" width="20" height="20" align="absmiddle" /> Private** | Models, speech and data stay on your Mac. Your data folder is readable only by you, and deleting it resets everything learned. |

---

## <img src="https://api.iconify.design/lucide/message-square-text.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> What you can ask

| Ask | What happens |
| :--- | :--- |
| "Open Safari", "press ⌘T", "type 'hello'" | Rules handle it instantly, with no model involved |
| "Close Spotify", "close the app", "hide WhatsApp", "close this tab" | Quits or hides the app, or presses the window key; "stop the music" never quits |
| "Open WhatsApp and message Archie that I'll be late" | Opens the chat (confirms a name that isn't exact, checks the header), types, asks before sending; a "no" clears the text |
| "Search for RG" … "message him I'm outside" | Opens that chat, then writes to whoever's chat is open |
| "Play Rakh Lo Tum Chupake by Arpit Bala" | Spotify search, then plays the best-matching song and checks it's the one playing |
| "Bit more", "again", "play it" | Follow-ups to your previous request (within 3 minutes) |
| "Search for RG in Telegram and send him hi" | Apps with no adapter: Gemma plans the steps from the screen, Clef does each one; Return after a message asks first |
| "Run git status in Ghostty" | Typed into a terminal you can see; otherwise runs quietly and shows `$ command → output` |
| "Play my liked songs on Spotify", "what's playing?", "set volume to 30" | The app's own scripting (AppleScript or deep links), with no clicking |
| "Archive the email from Sam", "make the text bold", "turn on dark mode" | **Clef** reads the app's Accessibility tree, picks the element, clicks, and checks it worked |
| "Book an Uber to the airport", "order a USB-C hub on Amazon", "autopilot: find a hotel in Goa under 3000" | **Autopilot** works through the site step by step (vision + accessibility); the final Book / Place order waits for you |
| "Fill in my name Ada Lovelace and ada@example.com" | Typed form fill: values come from your words, not from a language model |
| "Write a reply saying I'll be late" | Clef clicks Reply; **Gemma** writes only the text |
| "How big is my Downloads folder?" | Gemma writes a shell command; read-only ones run, anything else asks you first |
| "Learn this" … *(you demonstrate)* … "done" | Autm records the flow and writes it down as a skill you run by its trigger phrase |

---

## <img src="https://api.iconify.design/lucide/keyboard.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Controls

| Key or phrase | Does |
| :--- | :--- |
| **⌥Space** (hold) | Push-to-talk: speak, then release to send |
| **"Hey Autm, …"** | Wake word (opt-in, in onboarding) |
| **⌥Esc** | Stop the current task now, even if the backend hangs |
| **⌥⇧Esc** | Stop everything and clear the queue |
| "stop", "stop everything" | The same, by voice |
| "approve", "yes, do it" / "deny", "no" | Answer an approval prompt by voice |
| "learn this", "watch me" … "done" | Teach a skill |

New requests made while a task runs are **queued** (up to 5), never dropped or merged into the running task.

The **menu-bar orb** shows what Autm is doing: green while working, red while learning, faded when paused. Its menu has Stop, Pause Listening, Settings…, Open Data Folder and Quit. **Settings** covers:
- the look of the notch (surface, notch or island, tabs, accent) and the orb's palette, launching at login, the wake word and the shortcuts;
- the notch hub's tabs and live activities, now playing, calendar, weather and usage;
- models and their disk use, and removing Gemma's download;
- your taught skills, Autopilot (on or off, and its driver) and the Skill Store;
- privacy: the decision log, and forgetting everything learned.

---

## <img src="https://api.iconify.design/lucide/download.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Install a build

Every push to `main` publishes a build on the repo's **Releases** page, tagged `build-<commit>`. Version tags (`v1.0`…) publish normal releases.

1. Download `Autm-<commit>.dmg`, open it, and drag **Autm** to Applications.
2. Open Autm. macOS blocks the first launch because the build isn't notarized: go to **System Settings › Privacy & Security** and click **Open Anyway**.
3. Grant the permissions onboarding asks for. Later builds are signed with the same certificate, so you keep them.

The app embeds its own Python, so you don't need `uv` or this repo to run it. The models download on first launch. Check a download against `SHA256SUMS.txt` with `shasum -a 256 -c SHA256SUMS.txt`.

---

## <img src="https://api.iconify.design/lucide/rocket.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Build from source

### Requirements

- An Apple silicon Mac running **macOS 14.6 or later**. The best speech path (`SpeechAnalyzer`) needs macOS 26 or later; older versions fall back to on-device `SFSpeechRecognizer`.
- **Xcode 26+** with the Metal toolchain: `xcodebuild -downloadComponent MetalToolchain`.
- **[uv](https://docs.astral.sh/uv/)** and Python 3.12+.
- About 8 GB of disk for the models (`mlx-community/clef-flash-4bit`, `mlx-community/all-MiniLM-L6-v2-4bit` and `mlx-community/gemma-4-e2b-it-4bit`), downloaded from Hugging Face on first use, and 16 GB of memory or more. Clef and the encoder stay loaded; Gemma loads when needed and unloads after 5 idle minutes.

### Getting started

```sh
# 1. backend dependencies
cd backend && uv sync && cd ..

# 2. build and run the app from Xcode (scheme: autm-main), or:
xcodebuild -project autm-main.xcodeproj -scheme autm-main -configuration Debug build
open ~/Library/Developer/Xcode/DerivedData/autm-main-*/Build/Products/Debug/autm-main.app
```

The app starts the Python backend itself (`uv run --project backend python -m autm`), on a random loopback port with a per-launch token. Onboarding asks for the permissions below. The notch appears once you close it.

### Signing (important for permissions)

macOS ties Accessibility and Screen Recording grants to the app's code signature. The project signs with a local identity called **"Autm Dev"** (`CODE_SIGN_IDENTITY` in the project), so grants survive rebuilds. On a new machine, either:

- **Create the same identity:** make a self-signed code-signing certificate named *Autm Dev* (Keychain Access → Certificate Assistant → Create a Certificate → Code Signing, or with `openssl` + `security import` + `security add-trusted-cert -p codeSign`), or
- **Use your team:** in Xcode, set the target's *Signing & Capabilities* to your (free) Personal Team.

An ad-hoc ("Sign to Run Locally") build works, but macOS forgets its permissions on every rebuild.

### Permissions

| Permission | Why | Needed for |
| :--- | :--- | :--- |
| Accessibility | Read app UI and click/type | Anything inside apps |
| Screen Recording | Seeing the screen (optional) | Autopilot, screen questions, screenshots while teaching |
| Microphone | Voice | Push-to-talk, wake word, spoken approvals |
| Speech Recognition | Only on macOS 14–25 | Voice on older macOS |
| Automation (per app) | Spotify, Music, Safari… scripting | App adapters, asked once per app |

Reading Desktop, Documents or Downloads from a terminal command triggers macOS's one-time folder prompt; click **Allow**.

---

## <img src="https://api.iconify.design/lucide/layers.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Tech stack

| Technology | | Used for |
| :--- | :---: | :--- |
| **Swift · SwiftUI · AppKit** | <img src="https://api.iconify.design/simple-icons/swift.svg?color=%23F05138" width="28" /> | The app: notch panel, live activities, Settings, onboarding, the lock-screen player |
| **Metal** | <img src="https://api.iconify.design/simple-icons/apple.svg?color=%2371717a" width="28" /> | The orb (`Orb.metal`) and the aurora gradient |
| **Speech · Accessibility · CGEvent** | <img src="https://api.iconify.design/simple-icons/apple.svg?color=%2371717a" width="28" /> | On-device transcription, reading app UI, clicking and typing |
| **Python 3.13** | <img src="https://api.iconify.design/simple-icons/python.svg?color=%233776AB" width="28" /> | The backend: agent loop, actor, tools, learning |
| **MLX** | <img src="https://api.iconify.design/simple-icons/apple.svg?color=%2371717a" width="28" /> | Running Clef, the encoder and Gemma on Apple silicon |
| **Hugging Face** | <img src="https://api.iconify.design/simple-icons/huggingface.svg?color=%23FFD21E" width="28" /> | Model downloads (`clef-flash-4bit`, `all-MiniLM-L6-v2-4bit`, `gemma-4-e2b-it-4bit`) |
| **uv** | <img src="https://api.iconify.design/lucide/package.svg?color=%2371717a" width="28" /> | Dependencies, the embedded Python build |
| **GitHub Actions** | <img src="https://api.iconify.design/simple-icons/githubactions.svg?color=%232088FF" width="28" /> | Tests and a Debug build on pull requests, signed release builds on `main` |

---

## <img src="https://api.iconify.design/lucide/terminal.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Development

```sh
scripts/dev.sh test       # backend tests
scripts/dev.sh gen        # regenerate Swift + Python protocol types from protocol/messages.schema.json
scripts/dev.sh logs       # stream the app's logs (bridge, backend, voice, speech)
scripts/dev.sh bench      # actor benchmark over snapshot fixtures (--decider for the real model)
scripts/dev.sh backend    # run the backend in a terminal on port 8765 (see flags below)
scripts/dev.sh benchmark  # tool picking: rules, Clef, Gemma, the whole loop, your labeled sessions
cd backend && uv run python -m autm.bench    # model latency benchmark (Clef + Gemma)
uv run --with pillow --with numpy python scripts/brand.py   # regenerate the logo, icon and banner
```

**Never hand-edit** `AUTM/Bridge/Protocol.swift` or `backend/autm/protocol.py`. They're generated from the schema, which is also the single source of the guardrail word and key lists.

<details>
<summary><b>Releases and signing in CI</b></summary>
<br />

```sh
scripts/package.sh        # Release build → embedded Python → signed → dist/Autm-<sha7>.{dmg,zip} + SHA256SUMS.txt
```

`package.sh` runs three steps: `bundle.sh` embeds Python (python-build-standalone 3.13 via uv, dependencies from `uv.lock`) and the backend into `Contents/Resources`, `sign.sh` signs everything inside-out with the hardened runtime (entitlements in `config/`), and the result is packaged. GitHub Actions runs the same script (`.github/workflows/release.yml`). Pull requests run tests and a Debug build (`ci.yml`).

**One-time setup** so CI signs with your certificate (permissions then survive updates):

```sh
# Keychain Access › My Certificates › "Autm Dev" › Export… › autm-dev.p12 (choose a password)
base64 -i autm-dev.p12 | gh secret set AUTM_SIGNING_P12
gh secret set AUTM_SIGNING_PASSWORD          # the export password
rm autm-dev.p12
```

**Notarization** (once you have a paid Apple Developer account) needs these secrets, and then CI notarizes and staples automatically: `DEVELOPER_ID_P12`, `DEVELOPER_ID_PASSWORD`, `APPLE_ID`, `APPLE_TEAM_ID`, and `APPLE_APP_PASSWORD` (an app-specific password).

Hardened Runtime is on for Release only. Xcode Debug builds load a separate `.debug.dylib`, which library validation rejects under a self-signed certificate.

</details>

<details>
<summary><b>Debug launch flags</b> (<code>open … --args &lt;flag&gt; &lt;value&gt;</code>)</summary>
<br />

| Flag | Effect |
| :--- | :--- |
| `-AUTMSkipOnboarding YES` | Straight to the notch |
| `-AUTMOnboarding YES` | Always show onboarding |
| `-AUTMTask "<text>"` | Send one typed task once the backend is up |
| `-AUTMVoiceFile <path>` / `-AUTMWakeFile <path>` | Feed an audio file through push-to-talk / the wake word |
| `-AUTMWakeWord YES` | Wake word on for this launch |
| `-AUTMDemo YES` | UI-only demo timeline (no backend) |
| `-AUTMDevBoard YES` | Window with every orb state |
| `-AUTMLockPreview YES` | Show the lock-screen player and notch for 20 s without locking |
| `-AUTMActivitySnapshot <dir>` | Render the closed notch with each live activity and banner (notch and island) to PNGs, then quit |
| `-AUTMOrbSnapshot <dir>` / `-AUTMBrandSnapshot <dir>` | Render the orb's states and palettes / the transparent orbs `scripts/brand.py` composes the icon from |
| `-AUTMOpenSettings YES` | Open Settings once the backend is up |
| `-AUTMSettingsSnapshot <dir>` | Render every Settings page to PNGs off-screen, then quit (design review) |
| `-AUTMHubSnapshot <dir>` | Render the closed notch and every hub tab to PNGs off-screen, then quit |
| `-AUTMHubTab <tab>` | Open the notch pinned on a hub tab (`home`, `weather`, `calendar`, `todos`, …) |
| `-AUTMBackendEnv "K=V,K2=V2"` | Extra environment for the spawned backend (e.g. `AUTM_DEMO=control`) |
| `-AUTMBackendPort 8765 -AUTMBackendToken dev` | Connect to a backend you started with `scripts/dev.sh backend` |
| `-AUTMBackendDir <path>` | Use a different backend folder |

Backend environment: `AUTM_DATA_DIR` (data folder), `AUTM_MODELS=0` (don't load models), `AUTM_DEMO=1|control` (protocol / desktop-control demos), `AUTM_CAPTURE=1` (save snapshots as benchmark fixtures).

</details>

---

## <img src="https://api.iconify.design/lucide/folder-tree.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Project structure

```
AUTM/                 Swift app
├── Agents/           the orb: Metal shader, poses, palettes, pointer lean
├── Notch/            notch panel, task feed, approvals, and the hub (Hub/, widgets)
├── Widgets/          hub data stores: weather, calendar, timers, to-dos, now playing, usage…
├── Voice/            capture, SpeechAnalyzer, wake word, hotkeys
├── Control/          AX tree, actions, SafetyGate, recorder, permissions
├── Bridge/           backend process, WebSocket client, generated Protocol.swift
└── Settings/         the Settings window
backend/autm/         Python backend
├── agent/            routing ladder, Autopilot, queue, policies, terminal, app adapters, MCP client
├── actor/            Clef-first clicking: intent, matcher, forms
├── tools/            tool catalog and selection (weather, timers, calendar…)
├── store/            the Skill Store's ready-made workflows (catalog.yaml)
├── models/           Clef, the sentence encoder and Gemma workers
└── learn/            teach, author, benchmarks
protocol/             messages.schema.json (source of truth) + gen.py
scripts/              dev.sh, package / bundle / sign, brand.py
docs/                 ARCHITECTURE.md, SAFETY.md, BRAND.md, brand/
```

Your data is in `~/Library/Application Support/Autm/`, readable only by your user. It holds `decisions.jsonl` (the decision log), `skills/*.yaml` (taught workflows) and `memory.db` (what worked and what didn't). Delete the folder to reset everything Autm has learned.

---

## <img src="https://api.iconify.design/lucide/book-open.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Docs

| | |
| :--- | :--- |
| [**Architecture**](docs/ARCHITECTURE.md) | Process model, protocol, a task end to end, the two models, the actor, learning, file map |
| [**Safety**](docs/SAFETY.md) | Guardrails: approvals, the terminal policy, redaction, untrusted text |
| [**Brand**](docs/BRAND.md) | The orb, its palettes and states, the app icon, logo and banner |

---

## <img src="https://api.iconify.design/lucide/user.svg?color=%2371717a" width="24" height="24" align="absmiddle" /> Built by

| | | |
| :---: | :--- | :--- |
| <img src="https://github.com/Subham12R.png" width="60" style="border-radius: 50%;" /> | **Subham Karmakar** | [@Subham12R](https://github.com/Subham12R) |

---

<p align="center">
  <img src="docs/brand/autm-logo.png" width="72" /><br />
  <sub>Made on a Mac, for the notch. Your screen never leaves your machine.</sub>
</p>
