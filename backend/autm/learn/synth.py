"""Synthetic training data for Laya: in-app navigation, routing, the dictation guard and notch widgets.

`python -m autm.learn.synth [--out DIR] [--seed N]` writes:
  synth-train.jsonl     element choice + yes/no + routing + dictation examples (training apps)
  synth-heldout.jsonl   the same for apps never trained on (Telegram, Discord, Calendar),
                        to measure whether learning transfers to unfamiliar apps

Screens are modelled on real apps' accessibility trees (WhatsApp and Spotify from inspecting
them). Each task is phrased many ways; options come from the matcher's own top candidates, so
the negatives are the realistic near-misses Laya has to tell apart. Questions use the exact
run-time wording (prompts.py), so training moves the answers the actor really asks for.
"""

from __future__ import annotations

import argparse
import random
from dataclasses import dataclass
from pathlib import Path

from .. import prompts
from ..actor.matcher import Element
from .data import Example, _unique, choice_question, noul, save

NAMES = ["Archie", "Priya Sharma", "RG Bhaiya", "Sampad Ghosh", "Mom", "Rahul", "Ananya", "Garima Di", "Kabir",
         "Neha Verma", "Arjun", "Meera", "Rohan Das", "Isha", "Vikram", "Zoya", "Aditya Rao", "Sana"]
SONGS = ["Kill Chori", "Rakhlo Tum Chupaake", "Rehbara", "Gaya Kaam Se", "Kesariya", "Blinding Lights", "Tum Hi Ho"]
POLITE = ["", "", "", "can you ", "please ", "could you ", "hey autm, ", "okay so ", "go ahead and "]
HELDOUT_APPS = {"Telegram", "Discord", "Calendar"}


@dataclass
class Screen:
    app: str
    elements: list[tuple[str, str, str]]          # (kind, label, context)


@dataclass
class Task:
    phrasings: list[str]                           # may use {name}, {song}
    target: str                                    # label of the right element (may use {name})


def _chat_list(ctx: str, names: list[str]) -> list[tuple[str, str, str]]:
    return [("button", n, ctx) for n in names]


def screens(rng: random.Random) -> dict[str, tuple[Screen, list[Task]]]:
    names = rng.sample(NAMES, 7)
    n0, n1 = names[0], names[1]
    out: dict[str, tuple[Screen, list[Task]]] = {}

    out["WhatsApp"] = (Screen("WhatsApp", [
        ("button", "Edit", "WhatsApp"), ("button", "New Chat", "WhatsApp"), ("button", "More", "WhatsApp"),
        ("button", "All", "WhatsApp › List of chats"), ("button", "Unread", "WhatsApp › List of chats"),
        ("button", "Favourites", "WhatsApp › List of chats"), ("button", "Groups", "WhatsApp › List of chats"),
        ("button", "Archived", "WhatsApp › List of chats › Archived"),
        *_chat_list("WhatsApp › List of chats", names),
        ("button", n0, "WhatsApp"), ("button", f"Start video call with {n0}", "WhatsApp"),
        ("button", f"Start voice call with {n0}", "WhatsApp"), ("button", "Share media", "WhatsApp"),
        ("field", "Compose message", "WhatsApp"), ("button", "Emoji picker", "WhatsApp"),
        ("button", "Voice message", "WhatsApp"), ("button", "Go to most recent message", "WhatsApp")]), [
        Task(["open the chat with {n1}", "open {n1}'s chat", "go to my chat with {n1}", "click on {n1}",
              "select {n1}", "show me {n1}"], n1),
        Task(["start a new chat", "new chat", "create a new chat", "begin a new conversation"], "New Chat"),
        Task(["type in the message box", "click the message field", "focus the compose box",
              "put the cursor in the message field", "click where I type the message"], "Compose message"),
        Task(["attach a photo", "share a picture", "send an image", "attach media", "add an attachment"], "Share media"),
        Task(["video call {n0}", "start a video call", "facetime {n0}", "call {n0} on video"],
             f"Start video call with {n0}"),
        Task(["voice call {n0}", "call {n0}", "ring {n0}", "start a voice call"], f"Start voice call with {n0}"),
        Task(["show unread chats", "only unread", "filter unread messages"], "Unread"),
        Task(["show my groups", "open groups", "filter to groups"], "Groups"),
        Task(["open archived chats", "show archived", "go to archived"], "Archived"),
        Task(["record a voice note", "send a voice message", "hold to talk"], "Voice message"),
        Task(["open the emoji picker", "add an emoji", "insert emoji"], "Emoji picker"),
    ])

    out["Telegram"] = (Screen("Telegram", [
        ("search", "Search", "Chats"), *[("row", n, "Chats") for n in names[:5]], ("button", "New Message", "Toolbar"),
        ("button", "Settings", "Tab bar"), ("button", "Contacts", "Tab bar"), ("button", "Calls", "Tab bar"),
        ("field", "Message", "Chat"), ("button", "Attach", "Chat"), ("button", "Record Voice Message", "Chat"),
        ("button", n0, "Chat header"), ("button", "Call", "Chat header")]), [
        Task(["open the chat with {n1}", "go to {n1}", "click {n1}", "show my conversation with {n1}"], n1),
        Task(["search for someone", "click search", "search my chats", "find a chat"], "Search"),
        Task(["type a message", "click the message box", "focus the text field"], "Message"),
        Task(["attach a file", "add an attachment", "send a document"], "Attach"),
        Task(["call {n0}", "start a call", "ring them"], "Call"),
        Task(["open my contacts", "show contacts"], "Contacts"),
        Task(["new message", "write a new message", "compose a new message"], "New Message"),
    ])

    out["Slack"] = (Screen("Slack", [
        ("search", "Search Acme", "Top bar"), ("row", "general", "Channels"), ("row", "random", "Channels"),
        ("row", "design", "Channels"), *[("row", n, "Direct messages") for n in names[:3]],
        ("button", "New message", "Sidebar"), ("button", "Threads", "Sidebar"), ("button", "Activity", "Sidebar"),
        ("field", "Message #general", "Composer"), ("button", "Attach", "Composer"), ("button", "Send now", "Composer"),
        ("button", "Huddle", "Channel header")]), [
        Task(["go to the random channel", "open random", "switch to #random", "show the random channel"], "random"),
        Task(["open the design channel", "go to design"], "design"),
        Task(["message {n0} directly", "open my DM with {n0}", "go to {n0}'s messages"], n0),
        Task(["show threads", "open my threads"], "Threads"),
        Task(["show activity", "check mentions", "open activity"], "Activity"),
        Task(["start a huddle", "join the huddle", "open a call here"], "Huddle"),
        Task(["click the message box", "focus the composer", "type in general"], "Message #general"),
        Task(["search slack", "search the workspace", "click search"], "Search Acme"),
    ])

    out["Discord"] = (Screen("Discord", [
        ("button", "Direct Messages", "Servers"), ("button", "Gaming Club", "Servers"), ("button", "Add a Server", "Servers"),
        ("row", "general", "Text Channels"), ("row", "memes", "Text Channels"), ("row", "Lounge", "Voice Channels"),
        ("field", "Message #general", "Chat"), ("button", "Upload a File", "Chat"), ("button", "Mute", "User area"),
        ("button", "Deafen", "User area"), ("button", "User Settings", "User area")]), [
        Task(["open the memes channel", "go to memes", "switch to #memes"], "memes"),
        Task(["join the lounge", "join voice", "hop into the lounge"], "Lounge"),
        Task(["mute my mic", "mute myself", "turn off my microphone"], "Mute"),
        Task(["deafen", "turn off sound in discord", "stop hearing everyone"], "Deafen"),
        Task(["open my DMs", "show direct messages"], "Direct Messages"),
        Task(["upload a file", "attach something"], "Upload a File"),
        Task(["open discord settings", "user settings"], "User Settings"),
    ])

    out["Spotify"] = (Screen("Spotify", [
        ("button", "Go back", "Page: Spotify"), ("button", "Go forward", "Page: Spotify"), ("button", "Home", "Page: Spotify"),
        ("button", "Search", "Page: Spotify"), ("field", "What do you want to play?", "Page: Spotify"),
        ("button", "Browse", "Page: Spotify"), ("button", "Create", "Main"),
        ("button", "Liked Songs Pinned Playlist", "Main › Your Library › Liked Songs"),
        *[("row", s, "Spotify – Search › Search results") for s in SONGS[:5]],
        ("popup", f"More options for {SONGS[0]}", f"Search results › {SONGS[0]}"),
        ("button", "Add to Liked Songs", f"Search results › {SONGS[1]}"),
        ("button", "Previous", "Now playing bar › Player controls"), ("button", "Play", "Now playing bar › Player controls"),
        ("button", "Next", "Now playing bar › Player controls"),
        ("checkbox", "Enable repeat", "Now playing bar › Player controls"), ("checkbox", "Lyrics", "Now playing bar"),
        ("checkbox", "Queue", "Now playing bar"), ("button", "Mute", "Now playing bar"),
        ("checkbox", "Enter Full screen", "Now playing bar")]), [
        Task(["play {song}", "play the song {song}", "start {song}", "put on {song}"], "{song}"),
        Task(["skip this song", "next track", "play the next one"], "Next"),
        Task(["go back a song", "previous track", "play the last song again"], "Previous"),
        Task(["pause or play", "press play", "resume the music"], "Play"),
        Task(["show the lyrics", "open lyrics", "turn on lyrics"], "Lyrics"),
        Task(["show the queue", "what's next in the queue", "open queue"], "Queue"),
        Task(["turn on repeat", "repeat this song", "loop it"], "Enable repeat"),
        Task(["open my liked songs", "go to liked songs", "show my favourites"], "Liked Songs Pinned Playlist"),
        Task(["click the search box", "type in search", "focus the spotify search"], "What do you want to play?"),
        Task(["mute spotify", "silence it"], "Mute"),
        Task(["go full screen", "make spotify full screen"], "Enter Full screen"),
    ])

    out["Mail"] = (Screen("Mail", [
        ("button", "Get Mail", "Toolbar"), ("button", "New Message", "Toolbar"), ("button", "Archive", "Toolbar"),
        ("button", "Move to Junk", "Toolbar"), ("button", "Reply", "Toolbar"), ("button", "Reply All", "Toolbar"),
        ("button", "Forward", "Toolbar"), ("button", "Flag", "Toolbar"), ("search", "Search", "Toolbar"),
        ("row", "Inbox", "Sidebar"), ("row", "Sent", "Sidebar"), ("row", "Drafts", "Sidebar"), ("row", "Junk", "Sidebar"),
        *[("row", f"{n} — Re: plans", "Message list") for n in names[:3]]]), [
        Task(["check for new mail", "refresh mail", "get my email"], "Get Mail"),
        Task(["write a new email", "compose an email", "new message"], "New Message"),
        Task(["reply to this", "answer this email", "respond"], "Reply"),
        Task(["reply to everyone", "reply all"], "Reply All"),
        Task(["forward this email", "pass this on"], "Forward"),
        Task(["mark this as junk", "this is spam", "move it to junk"], "Move to Junk"),
        Task(["flag this", "flag this email", "mark it important"], "Flag"),
        Task(["show sent mail", "open sent", "go to sent messages"], "Sent"),
        Task(["open drafts", "show my drafts"], "Drafts"),
        Task(["open the email from {n0}", "read {n0}'s email", "show the mail from {n0}"], f"{n0} — Re: plans"),
    ])

    out["Safari"] = (Screen("Safari", [
        ("field", "Search or enter website name", "Toolbar"), ("button", "Back", "Toolbar"), ("button", "Forward", "Toolbar"),
        ("button", "New Tab", "Toolbar"), ("button", "Show Sidebar", "Toolbar"), ("button", "Share", "Toolbar"),
        ("button", "Reload this page", "Toolbar"), ("tab", "GitHub", "Tab bar"), ("tab", "YouTube", "Tab bar"),
        ("link", "Sign in", "Web page"), ("button", "Accept all cookies", "Web page")]), [
        Task(["click the address bar", "focus the url bar", "type a website"], "Search or enter website name"),
        Task(["go back", "previous page", "back a page"], "Back"),
        Task(["reload", "refresh the page", "reload this page"], "Reload this page"),
        Task(["open a new tab", "new tab"], "New Tab"),
        Task(["switch to the youtube tab", "go to youtube tab", "show youtube"], "YouTube"),
        Task(["switch to github", "open the github tab"], "GitHub"),
        Task(["sign in", "log in on this site", "click sign in"], "Sign in"),
        Task(["accept cookies", "dismiss the cookie banner", "allow cookies"], "Accept all cookies"),
        Task(["share this page", "share the link"], "Share"),
    ])

    out["Finder"] = (Screen("Finder", [
        ("row", "Recents", "Sidebar"), ("row", "Applications", "Sidebar"), ("row", "Desktop", "Sidebar"),
        ("row", "Documents", "Sidebar"), ("row", "Downloads", "Sidebar"), ("row", "iCloud Drive", "Sidebar"),
        ("button", "Back", "Toolbar"), ("button", "View", "Toolbar"), ("button", "Group", "Toolbar"),
        ("button", "Share", "Toolbar"), ("search", "Search", "Toolbar"), ("row", "resume.pdf", "Files"),
        ("row", "Screenshot 2026-10-01.png", "Files")]), [
        Task(["open my downloads", "go to downloads", "show the downloads folder"], "Downloads"),
        Task(["open documents", "show my documents"], "Documents"),
        Task(["go to the desktop folder", "show desktop files"], "Desktop"),
        Task(["show my applications", "open applications"], "Applications"),
        Task(["open the resume", "open resume.pdf", "show my resume"], "resume.pdf"),
        Task(["search my files", "search in finder", "click search"], "Search"),
        Task(["change the view", "switch view"], "View"),
        Task(["open icloud drive", "show icloud"], "iCloud Drive"),
    ])

    out["Notes"] = (Screen("Notes", [
        ("button", "New Note", "Toolbar"), ("button", "Delete", "Toolbar"), ("button", "Checklist", "Toolbar"),
        ("button", "Table", "Toolbar"), ("button", "Format", "Toolbar"), ("search", "Search", "Toolbar"),
        ("row", "Shopping", "Notes list"), ("row", "Ideas", "Notes list"), ("row", "Meeting notes", "Notes list"),
        ("field", "Note body", "Editor"), ("row", "All iCloud", "Folders")]), [
        Task(["make a new note", "create a note", "new note", "start a fresh note"], "New Note"),
        Task(["add a checklist", "make a checklist", "insert a to-do list"], "Checklist"),
        Task(["insert a table", "add a table"], "Table"),
        Task(["open my shopping note", "show the shopping list", "go to shopping"], "Shopping"),
        Task(["open the meeting notes", "show meeting notes"], "Meeting notes"),
        Task(["search my notes", "find a note"], "Search"),
        Task(["click into the note", "type in the note", "focus the note body"], "Note body"),
    ])

    out["System Settings"] = (Screen("System Settings", [
        ("search", "Search", "Sidebar"), ("row", "Wi-Fi", "Sidebar"), ("row", "Bluetooth", "Sidebar"),
        ("row", "Network", "Sidebar"), ("row", "Notifications", "Sidebar"), ("row", "Sound", "Sidebar"),
        ("row", "Focus", "Sidebar"), ("row", "Appearance", "Sidebar"), ("row", "Displays", "Sidebar"),
        ("row", "Battery", "Sidebar"), ("row", "Privacy & Security", "Sidebar"), ("radio", "Light", "Appearance"),
        ("radio", "Dark", "Appearance"), ("radio", "Auto", "Appearance"), ("checkbox", "Wi-Fi", "Wi-Fi")]), [
        Task(["turn on dark mode", "switch to dark", "make it dark"], "Dark"),
        Task(["use light mode", "switch to light appearance"], "Light"),
        Task(["open bluetooth settings", "go to bluetooth"], "Bluetooth"),
        Task(["open display settings", "show displays"], "Displays"),
        Task(["show battery settings", "open battery"], "Battery"),
        Task(["open privacy settings", "go to privacy and security"], "Privacy & Security"),
        Task(["open sound settings", "go to sound"], "Sound"),
        Task(["open notification settings", "notifications"], "Notifications"),
    ])

    out["Calendar"] = (Screen("Calendar", [
        ("button", "Today", "Toolbar"), ("button", "Add Event", "Toolbar"), ("radio", "Day", "View"),
        ("radio", "Week", "View"), ("radio", "Month", "View"), ("radio", "Year", "View"),
        ("button", "Previous", "Toolbar"), ("button", "Next", "Toolbar"), ("search", "Search", "Toolbar"),
        ("cell", "Standup 10:00", "Week grid"), ("cell", "Lunch with Priya 13:00", "Week grid")]), [
        Task(["go to today", "jump to today", "show today"], "Today"),
        Task(["add an event", "create a new event", "new event"], "Add Event"),
        Task(["show the week", "week view", "switch to week"], "Week"),
        Task(["month view", "show the whole month"], "Month"),
        Task(["next week", "go forward a week"], "Next"),
        Task(["open the standup", "show the standup meeting"], "Standup 10:00"),
    ])

    out["Ghostty"] = (Screen("Ghostty", [
        ("field", "Terminal", "Ghostty"), ("tab", "zsh", "Tab bar"), ("tab", "server", "Tab bar"),
        ("button", "New Tab", "Tab bar")]), [
        Task(["click the terminal", "focus the terminal", "type in the terminal"], "Terminal"),
        Task(["switch to the server tab", "go to server"], "server"),
        Task(["open a new terminal tab", "new tab"], "New Tab"),
    ])

    out["Messages"] = (Screen("Messages", [
        ("button", "Compose", "Toolbar"), ("search", "Search", "Sidebar"), *[("row", n, "Conversations") for n in names[:4]],
        ("field", "iMessage", "Conversation"), ("button", "Apps", "Conversation"), ("button", "Details", "Conversation")]), [
        Task(["open my conversation with {n1}", "go to {n1}", "text thread with {n1}"], n1),
        Task(["start a new message", "compose", "new text"], "Compose"),
        Task(["type a text", "click the message box", "focus imessage"], "iMessage"),
        Task(["show details", "conversation info"], "Details"),
    ])

    out["Google Chrome"] = (Screen("Google Chrome", [
        ("field", "Address and search bar", "Toolbar"), ("button", "Back", "Toolbar"), ("button", "Reload", "Toolbar"),
        ("button", "New Tab", "Tab strip"), ("tab", "Gmail", "Tab strip"), ("tab", "Docs", "Tab strip"),
        ("button", "Bookmark this tab", "Toolbar"), ("button", "Extensions", "Toolbar")]), [
        Task(["click the address bar", "focus the omnibox", "type a url"], "Address and search bar"),
        Task(["switch to gmail", "go to the gmail tab"], "Gmail"),
        Task(["bookmark this page", "save this tab as a bookmark"], "Bookmark this tab"),
        Task(["refresh", "reload the page"], "Reload"),
        Task(["show extensions", "open my extensions"], "Extensions"),
    ])

    out["Preview"] = (Screen("Preview", [
        ("button", "Zoom In", "Toolbar"), ("button", "Zoom Out", "Toolbar"), ("button", "Share", "Toolbar"),
        ("button", "Rotate", "Toolbar"), ("button", "Markup", "Toolbar"), ("button", "Sidebar", "Toolbar"),
        ("search", "Search", "Toolbar")]), [
        Task(["zoom in", "make it bigger", "enlarge"], "Zoom In"),
        Task(["zoom out", "make it smaller"], "Zoom Out"),
        Task(["rotate it", "turn the page sideways"], "Rotate"),
        Task(["mark it up", "annotate", "draw on it"], "Markup"),
    ])

    # a web view: nothing in the accessibility tree, only what Autm's eyes read off the screen
    seen = "seen on screen"
    out["Notion"] = (Screen("Notion", [
        ("text", "Getting Started", seen), ("text", "Quick Note", seen), ("text", "Personal Home", seen),
        ("text", "Share", seen), ("text", "Updates", seen), ("text", "Settings & members", seen),
        ("text", "New page", seen), ("text", "Search", seen), ("text", "Templates", seen), ("text", "Trash", seen),
        ("text", "Add a comment", seen), ("text", "Publish", seen)]), [
        Task(["share this page", "click share", "open the share menu"], "Share"),
        Task(["make a new page", "add a page", "create a page"], "New page"),
        Task(["open my quick note", "go to quick note"], "Quick Note"),
        Task(["open settings", "go to settings and members"], "Settings & members"),
        Task(["show templates", "browse templates"], "Templates"),
        Task(["open the trash", "see deleted pages"], "Trash"),
    ])

    out["Music"] = (Screen("Music", [
        ("row", "Listen Now", "Sidebar"), ("row", "Browse", "Sidebar"), ("row", "Recently Added", "Sidebar"),
        ("row", "Songs", "Sidebar"), ("search", "Search", "Sidebar"), ("button", "Play", "Player"),
        ("button", "Next", "Player"), ("button", "Shuffle", "Player"), ("button", "Lyrics", "Player")]), [
        Task(["show recently added", "what did I add recently"], "Recently Added"),
        Task(["all my songs", "show songs"], "Songs"),
        Task(["shuffle", "turn on shuffle"], "Shuffle"),
        Task(["skip", "next song"], "Next"),
    ])
    return out


# MARK: element-choice examples

def _elements(screen: Screen) -> list[Element]:
    return [Element(id=str(i), kind=k, label=l, context=c) for i, (k, l, c) in enumerate(screen.elements)]


def element_examples(rng: random.Random, rounds: int = 3) -> list[Example]:
    from ..actor.actor import candidates_for, rank_step
    from ..actor.intent import parse
    from ..agent.rules import clean

    out: list[Example] = []
    for r in range(rounds):
        for app, (screen, tasks) in screens(random.Random(rng.random())).items():
            els = _elements(screen)
            split = "heldout" if app in HELDOUT_APPS else "train"
            for ti, task in enumerate(tasks):
                song = rng.choice(SONGS)
                target_label = task.target.replace("{song}", song)
                target = next((e for e in els if e.label == target_label), None)
                if target is None:
                    continue
                for phrasing in task.phrasings:
                    request = (rng.choice(POLITE) + phrasing.replace("{song}", song)).strip()
                    request = request.replace("{n1}", target_label).replace("{n0}", target_label)
                    request = clean(request) or request          # exactly what the loop parses at run time
                    steps = parse(request).steps
                    if not steps:
                        continue
                    step = steps[-1]
                    cands = candidates_for(step, els) or els
                    order = rank_step(step, cands).top(6)
                    opts = [cands[i] for i in order]
                    if target not in opts:                 # the matcher missed it: exactly what to teach
                        opts = opts[:5] + [target]
                    rng.shuffle(opts)
                    if len(opts) < 2:
                        continue
                    state = {"task": request, "step": step.describe(), "app": app}
                    group = f"synth:{app}:{ti}"
                    labels = _unique([o.describe() for o in opts])
                    right = opts.index(target)
                    out.append(Example(state, choice_question(labels), right, source=f"synth-{split}", group=group, act=1))
                    out.append(Example(state, noul(prompts.laya_element_does(step.describe(), target.describe())), 1,
                                       source=f"synth-{split}", group=group))
                    for o in opts:
                        if o is not target and rng.random() < 0.5:
                            out.append(Example(state, noul(prompts.laya_element_does(step.describe(), o.describe())), 0,
                                               weight=0.5, source=f"synth-{split}", group=group))
    return out


# MARK: routing + dictation guard

ROUTES: dict[str, list[str]] = {
    "open_app": ["open {app}", "launch {app}", "bring up {app}", "start {app} for me", "switch to {app}",
                 "can you open {app}", "fire up {app}"],
    "ui_action": ["click the send button", "go to the random channel", "open the chat with {name}", "press play",
                  "switch to the youtube tab", "turn on dark mode in settings", "mute my mic in discord",
                  "select the second email", "scroll down", "close this popup", "click accept cookies",
                  "open the lyrics", "start a video call with {name}", "show unread chats", "go back a page"],
    "compose_text": ["write a reply saying I'll be late", "draft an email to {name} about the meeting",
                     "write a thank you note", "rewrite this to sound more polite", "summarize this paragraph",
                     "translate this to hindi", "type a short birthday wish"],
    "terminal": ["how big is my downloads folder", "how much disk space do I have", "list the files on my desktop",
                 "which process is using the most memory", "what's my ip address", "run git status",
                 "show the last five commits", "find all pdfs in documents", "how many files are in downloads"],
    "form_fill": ["fill in this form with my details", "sign me up with ada@example.com",
                  "put my name and email in the form", "fill out the address fields", "complete this signup form"],
}
APPS = ["Safari", "Spotify", "WhatsApp", "Notes", "Ghostty", "Slack", "Finder", "Telegram", "Discord", "Mail"]

INSTRUCTIONS = ["open spotify and play kill chori", "message archie that I'll be a bit late",
                "close the app", "turn the volume up a bit", "search for rg in whatsapp and say hi",
                "how big is my downloads folder", "go to the random channel in slack",
                "can you please open safari and go to github", "skip this song", "fill in this form for me",
                "this event is done so maybe you can remove the event from calendar",
                "write me a script that I have to say for my speech and turn the teleprompter on with that",
                "so I have a chat window open in whatsapp just write hi there",
                "can you see the screen my youtube is opened so find me a music there",
                "can you open mongodb and set up a database for me"]
CONVERSATION = ["okay so what's the main issue is that it can open apps but it cannot navigate through them",
                "I was telling my friend about this app yesterday and she thought it was cool",
                "yeah the meeting went fine I think we'll ship it next week",
                "honestly I don't know why the build keeps failing on my machine",
                "so basically the idea is that the notch shows what the agent is doing",
                "my mom called and said she'll be home late tonight",
                "it's hallucinating too much like if I say something it does something else",
                "we should probably grab lunch after the class ends"]


def routing_examples(rng: random.Random) -> list[Example]:
    from ..agent.rules import clean

    out: list[Example] = []
    for skill, phrasings in ROUTES.items():
        for i, p in enumerate(phrasings):
            for _ in range(2):
                req = (rng.choice(POLITE) + p.format(app=rng.choice(APPS), name=rng.choice(NAMES))).strip()
                req = clean(req) or req
                for key, q in prompts.LAYA_ROUTE.items():
                    out.append(Example({"request": req}, noul(q), int(key == skill), weight=1.0 if key == skill else 0.5,
                                       source="synth-train", group=f"route:{skill}:{i}"))
    for i, t in enumerate(INSTRUCTIONS):
        out.append(Example({"request": t}, noul(prompts.LAYA_IS_INSTRUCTION), 1, source="synth-train", group=f"guard:i{i}"))
    for i, t in enumerate(CONVERSATION):
        out.append(Example({"request": t}, noul(prompts.LAYA_IS_INSTRUCTION), 0, source="synth-train", group=f"guard:c{i}"))
    return out


def generate(seed: int = 7) -> tuple[list[Example], list[Example]]:
    rng = random.Random(seed)
    from .tool_data import examples as tool_examples       # the widgets are tools now (notch_data's phrasings)

    all_ex = element_examples(rng) + routing_examples(rng) + tool_examples(rng)
    train = [e for e in all_ex if e.source == "synth-train"]
    heldout = [e for e in all_ex if e.source == "synth-heldout"]
    return train, heldout


def main(argv: list[str] | None = None) -> None:
    from ..actor.log import data_dir

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    out = args.out or data_dir() / "synth"
    train, heldout = generate(args.seed)
    save(train, out / "synth-train.jsonl")
    save(heldout, out / "synth-heldout.jsonl")
    kinds = lambda xs: {k: sum(e.question["type"] == k for e in xs) for k in ("choice", "noul")}
    print(f"train {len(train)} {kinds(train)} | heldout apps {sorted(HELDOUT_APPS)} {len(heldout)} {kinds(heldout)} -> {out}")


if __name__ == "__main__":
    main()
