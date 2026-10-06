# Test log

Each round: you test the app, the log is captured (`<data>/testing/session.log`), `python -m autm.learn.review`
turns it into one row per request, the misses are labeled (`<data>/labels/session-*.jsonl`, held out: never
trained on), fixes go into code, flows are added (`learn/flows.py`), and only then Laya trains on the new
data (paraphrases of the labeled sentences and flows) and has to beat the active version on everything.

## Round 1 — 2026-10-05, Laya v4 (44 requests, 66% ok)

Fixed in code: teach recordings over 1 MB dropped the connection; "it's done" / "learn this how I do"; long
voice requests treated as dictation; "minimise all apps" muted the Mac (picks must contain the tool's words);
"move the brightness to full" moved a calendar event; Gemma inventing a brightness level; WhatsApp sending
"hi to whoever is open"; "volume to a full"; Wi-Fi, hide all apps, YouTube / web search and open in any
browser (Dia), Screen Recording message. Trained: v5 (held-out 93.9% → 95.2%, your sentences 79% → 88%).

## Round 2 — 2026-10-05, Laya v5 (40 requests, 67.5% ok)

What v5 got wrong, and what changed:

| Flaw | Example | Fix |
|---|---|---|
| Screen Recording prompt kept appearing | the system dialog | no background probing; only right after you press Allow |
| "Stop the music" not understood | "Stop the Spotify music" ×3 | `media.pause` / `media.play` drive whichever player runs (Spotify first), YouTube video too |
| Wrong player / wrong song | "Play me a music" → Apple Music; "Play my Spotify song" searched for it | same |
| Named app lost to a fuzzy guess | "Start the music in Spotify" → App Store | an app named in the sentence wins |
| "Volume full" asked louder / quieter | → 62% | parsed as 100% |
| "play the first song in YouTube" searched again | → new search | the YouTube phrase can't take "the first …"; fast front-app check |
| "play it" on a page failed (14 s) | | `page.pick` handles it / that / this one |
| Browser basics missing | go back, YouTube homepage, close the duplicate tab | browser keys (back, forward, reload, tabs, scroll) with a browser in front; "search for X" searches there |
| Deleting "the event from today's calendar" looked for “s” | | possessive days handled |
| Moving with no new time → Gemma made one up | "move the event from today's calendar" | asks which event (if vague) and "to when?" |
| Sheets | "open Google Sheets and make an expense sheet" failed; blank sheet got a table; no rename; "the current untitled spreadsheet" | one action; blank opens empty; `files.rename`; fill-the-open-one phrasing |
| "Create a playlist" played music | Laya's in-app pick skipped policy | in-app picks go through policy; `media.new_playlist` (⌘N) |
| Small talk failed | "So how it's going" | answered as chat |
| "Stop, what were you doing" → stopped timers | | stopping timers needs the word timer |
| Searches swallowed the next step | "search lo-fi on youtube and then play the second one" | the next step runs |
| Slow requests (25–83 s) | | training was running on the same GPU; never train while testing |

Data: 23 of your sentences labeled (held out), 18 new flows (44 in all, 122 clause labels), Gemma paraphrases
of both for training. Before training, with the fixes: flows 93% complete, your sentences 87% right.

## Round 3 — 2026-10-06, Laya v5 → v7 (114 requests, 64.9% ok)

What v5 got wrong, and what changed:

| Flaw | Example | Fix |
|---|---|---|
| Quitting Dia failed | "close my browser", "close Dia" → "Something went wrong" | Dia answers an AppleScript quit with -128; a browser is ended like the Dock's Quit (it keeps its tabs), other apps say they asked to confirm |
| Closing a tab by its site | "close YouTube", "quit the YouTube tab in the active browser" (ui_action, 47 s) | `browser.close_site_tab` (Dia / Chrome / Arc / Safari scripting, ⌘W fallback), `browser.close_current_tab` |
| YouTube requests went to Spotify | "in YouTube, play the second video" → Spotify search | "YouTube / video / shorts / tab / browser" veto Spotify; saying where brings that browser forward, then `page.pick` |
| "Stop the YouTube music" → "Nothing is playing" | ×3 | `media.pause` pauses video and audio in any tab (JavaScript through the browser's own scripting) |
| Scrolling a browser that isn't in front | "scroll down in YouTube" (18 s, failed) | `browser.scroll`; page keys are Page Up / Down (Space paused YouTube) |
| Private window | "open incognito mode, my browser" → terminal | `browser.private_window` |
| Mute | "mute my sound" → terminal; "mute the browser" → `killall -9 Safari` | `mac.mute` takes "my sound"; `media.video_mute`; the terminal never ends an app unless you said to |
| Time and date | "what's the time" → timers; "today's date" → not understood | `mac.clock` |
| Trash | "empty my recycle bin" | `finder.empty_trash` (asks first) |
| Window layout | "make my terminal half my screen", "split layout" | `window.tile` (Window › Move & Resize) |
| Last notification | "tell me my last notification" | `notch.show_notices` |
| Notes | "In the notes app, create a new note and name it X" dropped as conversation | named-note trigger; "in the X app, …" counts as addressed |
| Repos and PRs | "check my repose", "open my get up and check the PRs" | `web.github` |
| Background process | "steam is running in the background, close the process" | quit rule; helpers end only when you say process / background |
| Routines | "create a workflow: when I say start dev, open Cursor, my terminal and Spotify…" → terminal | spoken routines saved as skills, run as a chain |
| Small ones | "open gallery", "remove the current event of today", "open uh, incognito", Spotify playlist rows "didn't start" | Photos alias, delete filler, mid-sentence fillers, a new song counts as playing |

Data: 46 of your sentences labeled (held out), 12 new flows, 317 + 1120 Gemma paraphrases, synth regenerated
(51,128 train). Trained: **v7** (held-out 95.2% → 96.2%, decision log 97.1% → 97.5%, replay agreement 96%;
20.5 min). Benchmark without Gemma: your sentences 83.9% → 86.0%, end-to-end flows 86.8% (same), Laya alone on
held-out tool phrasings 35.0% → 30.0% (more "no pick", which falls to Gemma). v6 (trained in Round 2, within
noise) was never made current.


## Round 4 — 2026-10-07, Laya v7 → v8 (no test session; Autopilot and the Skill Store)

New data: 30 long-task goals (rides, shopping, food, tickets: "book an uber to the airport", "add a usb c hub to
my amazon cart") as "no tool" for every tool, 20 trained and 10 held out (`tool_data.AUTOPILOT_GOALS`); they belong
to Autopilot, whose rule (`autopilot.wants`) routes none of the 2,769 existing flow, tool and labeled phrasings.
Synth regenerated (51,308 train, 14,708 held out). Trained **v8** (22 min): held-out 96.18% → 96.32% (loss 0.126 →
0.116), decision log 97.7% → 98.3%, replay agreement 95.3%. Benchmark with Gemma: end-to-end flows 89.5% (same),
your sentences 92.5% (same), Laya + Gemma on held-out tool phrasings 50.0% → 49.2%, wrong tool 3.3% → 1.7%.
Without Gemma: your sentences 87.1% → 90.3%, flows 86.8% → 78.9% (v8 declines three paraphrases v7 picked:
"hold the countdown for a sec", "snap what's on my screen", "where did I write down the router password";
Gemma recovers them). Made current: a tie on everything else, with half the wrong picks.
