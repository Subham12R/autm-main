<img src="docs/brand/autm-logo.png" width="160" alt="Autm mascot" align="right">

# Autm

An on-device Mac agent that lives in your notch. Say "Hey Autm, …" or hold **⌥Space** and speak (or type), and it works inside your apps for you: clicking, typing, filling forms, running safe terminal commands, controlling Spotify and other apps, while a small mascot in the notch shows what it's doing.

Everything runs on your Mac: Apple's on-device speech recognition, a 421M decision model (**Laya**) that drives the mouse and keyboard, and a small language model (**Gemma 4 E2B**) used only when new words have to be written. No audio, screenshots or screen contents leave the machine.

> Status: working prototype (milestones M0–M9). See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together, [docs/SAFETY.md](docs/SAFETY.md) for the guardrails and [docs/BRAND.md](docs/BRAND.md) for the mascot and logo.

## What it can do

| Ask | What happens |
|---|---|
| "Open Safari", "press ⌘T", "type 'hello'" | Rules handle it instantly, with no model involved |
| "Close Spotify", "close the app", "hide WhatsApp", "close this tab" | Quits or hides the app, or presses the window key; "stop the music" never quits |
| "Open WhatsApp and message Archie that I'll be late" | Opens the chat (confirms a name that isn't exact, checks the header), types, asks before sending; a "no" clears the text |
| "Search for RG" … "message him I'm outside" | Opens that chat, then writes to whoever's chat is open |
| "Play Rakh Lo Tum Chupake by Arpit Bala" | Spotify search, then plays the best-matching song and checks it's the one playing |
| "Bit more", "again", "play it" | Follow-ups to your previous request (within 3 minutes) |
| "Search for RG in Telegram and send him hi" | Apps with no adapter: Gemma plans the steps from the screen, Laya does each one; Return after a message asks first |
| "Run git status in Ghostty" | Typed into a terminal you can see; otherwise runs quietly and shows `$ command → output` |
| "Play my liked songs on Spotify", "what's playing?", "set volume to 30" | The app's own scripting (AppleScript or deep links), with no clicking |
| "Archive the email from Sam", "make the text bold", "turn on dark mode" | **Laya** reads the app's Accessibility tree, picks the element, clicks, and checks it worked |
| "Fill in my name Ada Lovelace and ada@example.com" | Typed form fill: values come from your words, not from a language model |
| "Write a reply saying I'll be late" | Laya clicks Reply; **Gemma** writes only the text |
| "How big is my Downloads folder?" | Gemma writes a shell command; read-only ones run, anything else asks you first |
| "Learn this" … *(you demonstrate)* … "done" | Autm records the flow, writes it down as a skill, and practices it (on-device fine-tuning) |

Risky steps (Send, Delete, Buy, Submit…, ⌘↩, typing into password fields) always show **Approve / Deny** in the notch. You can answer by clicking, or just say "approve" or "no".

## Controls

| | |
|---|---|
| **⌥Space** (hold) | Push-to-talk: speak, then release to send |
| **"Hey Autm, …"** | Wake word (opt-in, in onboarding) |
| **⌥Esc** | Stop the current task now, even if the backend hangs |
| **⌥⇧Esc** | Stop everything and clear the queue |
| "stop", "stop everything" | The same, by voice |
| "approve", "yes, do it" / "deny", "no" | Answer an approval prompt by voice |
| "learn this", "watch me" … "done" | Teach a skill |
| "practice", "roll back the training" | Train Laya on your corrections / undo the last training |

New requests made while a task runs are **queued** (up to 5), never dropped or merged into the running task.

The **menu-bar mascot** shows what Autm is doing (green while working, red while learning, faded when paused). Its menu has Stop, Pause Listening, Settings…, Open Data Folder and Quit. **Settings** covers:
- launching at login, the wake word and the shortcuts;
- models and their disk use, rolling back training, and removing Gemma's download;
- your taught skills (delete any of them);
- privacy: turning the decision log on or off, clearing it, and forgetting everything learned;
- the build version.

## Install a build

Every push to `main` publishes a build on the repo's **Releases** page, tagged `build-<commit>`. Version tags (`v1.0`…) publish normal releases.

1. Download `Autm-<commit>.dmg`, open it, and drag **Autm** to Applications.
2. Open Autm. macOS blocks the first launch because the build isn't notarized: go to **System Settings › Privacy & Security** and click **Open Anyway**.
3. Grant the permissions onboarding asks for. Later builds are signed with the same certificate, so you keep them.

The app embeds its own Python, so you don't need `uv` or this repo to run it. The models download on first launch. Check a download against `SHA256SUMS.txt` with `shasum -a 256 -c SHA256SUMS.txt`.

## Requirements

- An Apple silicon Mac running **macOS 14.6 or later**. The best speech path (`SpeechAnalyzer`) needs macOS 26 or later; older versions fall back to on-device `SFSpeechRecognizer`.
- **Xcode 26+** with the Metal toolchain: `xcodebuild -downloadComponent MetalToolchain`.
- **[uv](https://docs.astral.sh/uv/)** and Python 3.12+.
- A few GB of disk for the models (`aac6fef/laya-mlx` and `mlx-community/gemma-4-e2b-it-4bit`), downloaded from Hugging Face on first use. Laya stays loaded; Gemma loads when needed and unloads after 5 idle minutes.

## Getting started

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
|---|---|---|
| Accessibility | Read app UI and click/type | Anything inside apps |
| Screen Recording | Window screenshots (optional) | Screenshots, screenshots while teaching |
| Microphone | Voice | Push-to-talk, wake word, spoken approvals |
| Speech Recognition | Only on macOS 14–25 | Voice on older macOS |
| Automation (per app) | Spotify, Music, Safari… scripting | App adapters, asked once per app |

Reading Desktop, Documents or Downloads from a terminal command triggers macOS's one-time folder prompt; click **Allow**.

## Development

```sh
scripts/dev.sh test       # backend tests (194)
scripts/dev.sh gen        # regenerate Swift + Python protocol types from protocol/messages.schema.json
scripts/dev.sh logs       # stream the app's logs (bridge, backend, voice, speech)
scripts/dev.sh bench      # actor benchmark over snapshot fixtures (--laya for the real model)
scripts/dev.sh backend    # run the backend in a terminal on port 8765 (see flags below)
scripts/dev.sh train      # train Laya's head on the decision log + taught skills
cd backend && uv run python -m autm.bench    # model latency benchmark (Laya + Gemma)
```

### Releases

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

**Never hand-edit** `AUTM/Bridge/Protocol.swift` or `backend/autm/protocol.py`. They're generated from the schema, which is also the single source of the guardrail word and key lists.

### Debug launch flags (`open … --args <flag> <value>`)

| Flag | Effect |
|---|---|
| `-AUTMSkipOnboarding YES` | Straight to the notch |
| `-AUTMOnboarding YES` | Always show onboarding |
| `-AUTMTask "<text>"` | Send one typed task once the backend is up |
| `-AUTMVoiceFile <path>` / `-AUTMWakeFile <path>` | Feed an audio file through push-to-talk / the wake word |
| `-AUTMWakeWord YES` | Wake word on for this launch |
| `-AUTMDemo YES` | UI-only demo timeline (no backend) |
| `-AUTMDevBoard YES` | Window with every mascot state |
| `-AUTMOpenSettings YES` | Open Settings once the backend is up |
| `-AUTMSettingsSnapshot <dir>` | Render every Settings page to PNGs off-screen, then quit (design review) |
| `-AUTMHubSnapshot <dir>` | Render the closed notch and every hub tab to PNGs off-screen, then quit |
| `-AUTMHubTab <tab>` | Open the notch pinned on a hub tab (`home`, `weather`, `calendar`, `todos`, …) |
| `-AUTMBackendEnv "K=V,K2=V2"` | Extra environment for the spawned backend (e.g. `AUTM_DEMO=control`) |
| `-AUTMBackendPort 8765 -AUTMBackendToken dev` | Connect to a backend you started with `scripts/dev.sh backend` |
| `-AUTMBackendDir <path>` | Use a different backend folder |

Backend environment: `AUTM_DATA_DIR` (data folder), `AUTM_MODELS=0` (don't load models), `AUTM_DEMO=1|control` (protocol / desktop-control demos), `AUTM_CAPTURE=1` (save snapshots as benchmark fixtures).

## Where things live

```
AUTM/                 Swift app (notch UI, voice, desktop control, safety gate, recorder)
backend/autm/         Python backend (agent loop, Laya-first actor, models, learning, guardrails)
protocol/             messages.schema.json (source of truth) + gen.py
scripts/dev.sh        dev helpers
docs/                 ARCHITECTURE.md, SAFETY.md
```

Your data is in `~/Library/Application Support/Autm/`, readable only by your user. It holds `decisions.jsonl` (the decision log), `skills/*.yaml` (taught workflows), `skills/*.examples.jsonl` (training data) and `laya-adapters/` (fine-tuned decision heads, with rollback). Delete the folder to reset everything Autm has learned.
