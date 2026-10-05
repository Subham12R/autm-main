"""Synthetic training data for the notch pipeline: which widget action a request asks for.

Every notch intent (apps/notch.py) gets two sets of phrasings: TRAIN ones Laya learns from, and
HELDOUT ones it never sees, which measure whether it learned the intent or just the words.
Negatives are the near misses that really happen: widget words in a request for something else
("message mom that the weather is nice", "open the calendar app", "click join meeting").

Questions use the run-time wording (prompts.LAYA_IS_NOTCH, prompts.laya_notch_does), so training
moves exactly the answers the loop uses. Each request gets the gate question plus "This request
asks to <intent>." for its intent (yes) and for the intents it's most easily confused with (no):
the same widget's other actions always, a few others at random. Held-out requests get every
intent, so evaluation asks exactly what the pipeline asks.
"""

from __future__ import annotations

import random

from .. import prompts
from .data import Example, noul

DUR = ["5 minutes", "ten minutes", "an hour", "90 seconds", "half an hour", "25 mins", "2 hours", "three minutes"]
ITEM = ["buy milk", "call the bank", "renew my passport", "finish the slides", "pick up laundry",
        "pay the electricity bill", "email the landlord", "book flights", "water the plants"]
EVENT = ["lunch with Rahul", "dentist", "team standup", "design review", "call with mom", "gym", "interview with Priya",
         "1:1 with Kabir", "dinner with Zoya"]
WHEN = ["tomorrow at 1pm", "on monday at 10am", "friday at 4", "today at 6pm", "on the 12th at noon", "tonight",
        "on oct 20 at 3pm", "next tuesday at 11"]
LABEL = ["pasta", "laundry", "tea", "focus", "workout", "eggs"]
CITY = ["Delhi", "Bangalore", "London", "Tokyo"]
APP = ["Xcode", "Safari", "Slack", "Chrome", "Figma"]
POLITE = ["", "", "", "can you ", "please ", "hey autm, ", "okay ", "could you "]
# intents on the same widget: the hard negatives ("show my calendar" vs "add an event")
FAMILIES = [{"show_calendar", "add_event", "delete"}, {"show_reminders", "add_reminder", "delete"},
            {"show_todos", "add_todo", "complete_todo", "add_reminder"}, {"start_timer", "stop_timers", "show_timers"},
            {"show_system", "show_usage", "show_screentime", "show_coding", "show_batteries", "show_notices"}, {"show_music", "show_home"}]


# intent key -> (train phrasings, held-out phrasings)
PHRASES: dict[str, tuple[list[str], list[str]]] = {
    "show_weather": ([
        "what's the weather", "how's the weather today", "is it going to rain", "weather", "show me the forecast",
        "how hot is it outside", "do I need an umbrella", "what's the temperature", "is it cold out",
        "weather in {city}", "will it rain tomorrow", "what's it like outside", "is it sunny out",
        "how warm is it today", "do I need a coat", "what's the temperature like right now", "is it nice out",
    ], [
        "should I carry a jacket today", "is it chilly outside", "any rain coming", "how's it looking outside",
    ]),
    "show_calendar": ([
        "show my calendar", "what's on my calendar today", "what's my next meeting", "do I have any meetings",
        "what's on today", "what does my day look like", "when's my next call", "show my schedule",
        "am I free this afternoon", "what's my agenda", "any events today", "what do I have going on today",
        "what's coming up today", "when am I free", "how busy am I tomorrow", "what's on for this evening",
        "do I have anything at 4", "what meetings do I have",
    ], [
        "anything on my plate today", "am I busy at 3", "what's next on my schedule", "how packed is my day",
    ]),
    "add_event": ([
        "add {event} {when} to my calendar", "schedule {event} {when}", "put {event} on my calendar {when}",
        "create an event {event} {when}", "book {event} {when}", "set up a meeting with Arjun {when}",
        "new event {event} {when}", "add {event} to my calendar", "schedule a call with Meera {when}",
        "make a calendar event for {event} {when}", "I've got {event} {when}, put it on my calendar",
        "remember I have {event} {when}, add it to the calendar", "slot in {event} {when}",
        "{event} {when}, add that to my calendar", "can you schedule {event} for {when}",
    ], [
        "block {when} for {event}", "pencil in {event} {when}", "I have {event} {when}, add it",
        "throw {event} on the calendar for {when}",
    ]),
    "delete": ([
        "delete my 3pm meeting", "remove the dentist appointment", "clear all my reminders",
        "cancel tomorrow's standup", "delete the {event} event", "remove {event} from my calendar",
        "drop my {event} from the calendar", "erase all my reminders", "take {event} off my calendar",
    ], [
        "get rid of my meeting with Rahul", "wipe my calendar for friday",
    ]),
    "show_reminders": ([
        "show my reminders", "what are my reminders", "my reminders", "read me my reminders",
        "check my reminders", "what do I need to remember",
        "did I set any reminders", "read out my reminders",
    ], [
        "anything I was supposed to remember", "list what I asked you to remind me",
    ]),
    "add_reminder": ([
        "remind me to {item}", "remind me to {item} in {dur}", "remind me to {item} at 5pm",
        "add {item} to my reminders", "set a reminder to {item}", "create a reminder for {item} tomorrow",
        "remind me about {item} tonight", "make sure I {item} at 7", "alert me to {item} in {dur}",
        "set an alarm to {item} in {dur}", "I need a reminder to {item}", "tell me to {item} later today",
    ], [
        "don't let me forget to {item}", "ping me to {item} in {dur}", "nudge me to {item} at 6",
    ]),
    "show_todos": ([
        "show my to-dos", "what's on my to-do list", "my todo list", "what are my to-dos", "open my to-do list",
        "list my todos", "what's left on my list", "what tasks do I have",
        "show my tasks",
    ], [
        "what do I still have to do", "what's pending on my list",
    ]),
    "add_todo": ([
        "add {item} to my to-do list", "add {item} to my todos", "new to-do {item}", "create a todo {item}",
        "put {item} on my to-do list", "add a to-do: {item}", "write down {item} as a task",
        "new task {item}", "add a task to {item}", "save {item} to my list",
    ], [
        "jot down {item} on my list", "stick {item} on my todo list", "I need to {item}, put it on my list",
    ]),
    "complete_todo": ([
        "check off {item}", "tick off {item}", "mark {item} as done on my to-do list", "cross off {item}",
        "check off {item} from my todos", "done with {item}, mark it", "I've finished {item}",
        "complete the {item} task",
    ], [
        "I finished {item}, tick it", "{item} is done, cross it off my list",
    ]),
    "start_timer": ([
        "set a timer for {dur}", "start a {dur} timer", "timer for {dur}", "set a {label} timer for {dur}",
        "start a timer for {dur}", "{dur} timer", "put a timer on for {dur}", "countdown {dur}",
        "time me for {dur}", "set a countdown of {dur}", "wake me up in {dur}", "{dur} on the timer please",
    ], [
        "give me {dur} on the clock", "time {dur} for me", "start counting down {dur}",
    ]),
    "stop_timers": ([
        "stop the timer", "cancel the timer", "stop all timers", "clear my timers", "kill the timer",
        "turn the timer off", "end my countdown", "forget the timer",
    ], [
        "turn off the countdown", "never mind the timer",
    ]),
    "show_timers": ([
        "show my timers", "how much time is left", "how long is left on the timer", "check the timer",
    ], [
        "how's my countdown going", "time left?",
    ]),
    "show_music": ([
        "what's playing", "what song is this", "what's this song", "show now playing", "who sings this",
        "show me the music player",
    ], [
        "name of this track", "which song is on right now",
    ]),
    "show_system": ([
        "how much battery is left", "what's my battery", "show system stats", "how's my mac doing",
        "check cpu usage", "how much memory is used", "how much disk space is free", "battery percentage",
        "is my mac running slow", "how full is my disk", "how much power do I have left", "what's eating my cpu",
    ], [
        "is my laptop running hot on cpu", "how much charge do I have", "is my ram full",
    ]),
    "show_usage": ([
        "show my ai usage", "how much claude have I used", "check my codex limits", "how many tokens today",
        "what's my claude usage", "show my token usage", "copilot usage", "how much have I spent on claude",
    ], [
        "am I close to my claude limit", "how many credits do I have left on codex", "token spend this week",
    ]),
    "show_screentime": ([
        "show my screen time", "how much screen time today", "what's my screen time", "screen time",
        "how long have I been on my mac today", "which apps did I use the most", "how much time did I spend in {app}",
        "check my screen time this week", "how long was I on the laptop today",
    ], [
        "where did my day go on the computer", "how many hours have I been staring at the screen",
    ]),
    "show_batteries": ([
        "how much battery do my airpods have", "airpods battery", "show my device batteries", "check my mouse battery",
        "is my keyboard low", "what's my headphones battery", "show battery levels", "battery of my devices",
    ], [
        "are my earbuds charged", "how's the charge on my trackpad",
    ]),
    "show_coding": ([
        "show my coding sessions", "what are my agents doing", "is claude still running", "which sessions are running",
        "show my claude code sessions", "what's codex working on", "list my ai agents", "are my agents done",
    ], [
        "how are my coding agents getting on", "anything waiting for me in claude code",
    ]),
    "show_notices": ([
        "tell me my last notification", "read my latest notification", "what was my last notification",
        "any new notifications", "show my notifications", "check my alerts", "what's my delivery status",
        "read me the latest alert", "do I have any notifications", "what's my order status",
    ], [
        "what did that last ping say", "where's my food order at",
    ]),
    "show_home": ([
        "show the notch", "open the dashboard", "show my widgets", "show me the overview",
    ], [
        "bring up the notch",
    ]),
}

NEGATIVES = ([
    "open the calendar app", "open spotify", "message mom that the weather is nice",
    "write an email about tomorrow's meeting", "play blinding lights on spotify", "turn the volume up",
    "how big is my downloads folder", "send the meeting notes to Priya", "draft a reply saying I'll join the meeting",
    "click the join meeting button", "mute my mic in the meeting", "open the reminders app", "next song",
    "text Arjun I'm running 10 minutes late", "find the calendar invite email", "close this tab",
    "open whatsapp and message Kabir", "fill in this form", "go back a page",
], [
    "reply to the thread about the battery issue", "go to the next slide",
    "message zoya that the gym is closed today", "write a todo app in python",
])


def _fill(text: str, rng: random.Random) -> str:
    return text.format(dur=rng.choice(DUR), item=rng.choice(ITEM), event=rng.choice(EVENT), when=rng.choice(WHEN),
                       label=rng.choice(LABEL), city=rng.choice(CITY), app=rng.choice(APP))


def examples(rng: random.Random, rounds: int = 3) -> list[Example]:
    from ..agent.apps.notch import NOTCH
    from ..agent.rules import clean

    desc = {i.key: i.description for i in NOTCH.intents}
    out: list[Example] = []

    def add(text: str, key: str | None, split: str, group: str) -> None:
        req = (rng.choice(POLITE) + text).strip()
        state = {"request": clean(req) or req}
        src = f"synth-{split}"
        out.append(Example(state, noul(prompts.LAYA_IS_NOTCH), int(key is not None), source=src, group=group))
        # every other intent is a "no": the same widget's other actions count most (the confusable
        # ones), the rest lightly; with only a few negatives Laya learned to say yes too easily
        family = set().union(*(f for f in FAMILIES if key in f)) - {key} if key else set()
        if key is not None:
            out.append(Example(state, noul(prompts.laya_notch_does(desc[key])), 1, weight=2.0, source=src, group=group))
        for k in desc:
            if k != key:
                out.append(Example(state, noul(prompts.laya_notch_does(desc[k])), 0,
                                   weight=0.6 if k in family else 0.25, source=src, group=group))

    for key, (train, held) in PHRASES.items():
        for split, phrases in (("train", train), ("heldout", held)):
            for pi, p in enumerate(phrases):
                for _ in range(rounds if "{" in p else 1):
                    add(_fill(p, rng), key, split, f"notch:{key}:{split}:{pi}")
    for split, phrases in (("train", NEGATIVES[0]), ("heldout", NEGATIVES[1])):
        for pi, p in enumerate(phrases):
            add(p, None, split, f"notch:none:{split}:{pi}")
    return out
