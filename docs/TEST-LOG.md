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
