# Autm

An on-device Mac agent that lives in your notch. Say "Hey Autm, …" or hold **⌥Space** and speak (or type), and it works inside your apps for you: clicking, typing, filling forms, running safe terminal commands, controlling Spotify and other apps, while a small mascot in the notch shows what it's doing.

Everything runs on your Mac: Apple's on-device speech recognition, a 421M decision model (**Laya**) that drives the mouse and keyboard, and a small language model (**Gemma 4 E2B**) used only when new words have to be written. No audio, screenshots or screen contents leave the machine.

> Status: working prototype (milestones M0–M9). See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it fits together and [docs/SAFETY.md](docs/SAFETY.md) for the guardrails.

## What it can do

| Ask | What happens |
|---|---|
| "Open Safari", "press ⌘T", "type 'hello'" | Rules handle it instantly, with no model involved |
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
