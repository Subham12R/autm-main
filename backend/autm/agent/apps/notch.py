"""Autm's own notch widgets: weather, calendar, reminders, to-dos, timers, music, system, AI usage.

Clef shows the widget in the notch and answers in one line (spoken for voice requests). Swift owns
the data (EventKit, Open-Meteo, the players), so every intent is one `widget` request; Swift opens
the tab and replies with the answer.

Triggers are anchored on the cleaned request so they only take requests that are about a widget:
"show my calendar" opens the widget, "open calendar" still opens the app, and "message mom that
the weather is nice" stays a message. Paraphrases the rules miss go to Clef (notch_pipeline.py),
and every intent has a policy (POLICY below): what it may change and when it asks first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .base import AppAdapter, Ctx, Intent

_TODO = r"(?:to-?do|todo)(?: list)?s?"
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
            "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90, "couple of": 2,
            "few": 3}
_UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "mins": 60, "minute": 60,
          "minutes": 60, "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600}
_NUM = r"\d+(?:\.\d+)?|" + "|".join(sorted((re.escape(k) for k in _NUMBERS), key=len, reverse=True))
_DURATION = re.compile(rf"\b(?P<n>{_NUM})\s*(?P<u>{'|'.join(sorted(_UNITS, key=len, reverse=True))})\b", re.I)


def parse_duration(text: str) -> float | None:
    """'5 minutes' / '1 hour 30 minutes' / 'ninety seconds' / 'half an hour' / '2 and a half minutes'."""
    t = text.lower()
    total = 0.0
    if m := re.search(r"\bhalf an? (hour|minute)\b", t):
        total += _UNITS[m.group(1)] / 2
        t = t[:m.start()] + t[m.end():]
    for m in _DURATION.finditer(t):
        n = m.group("n").lower()
        value = float(n) if n[0].isdigit() else _NUMBERS[n]
        unit = _UNITS[m.group("u").lower()]
        if re.match(r"\s+and a half\b", t[m.end():]):               # "an hour and a half"
            value += 0.5
        total += value * unit
    if not total and (m := re.search(rf"\b(?P<n>{_NUM})\s+and a half (?P<u>hours?|minutes?)\b", t)):  # "2 and a half"
        n = m.group("n")
        total = ((float(n) if n[0].isdigit() else _NUMBERS[n]) + 0.5) * _UNITS[m.group("u")]
    return total or None


def parse_when(text: str, now: datetime | None = None) -> tuple[str, float | None]:
    """Split a reminder into what and when: 'call mom in 20 minutes' -> ('call mom', 1200),
    'take out the trash at 7pm' -> ('take out the trash', seconds until 7pm), else (text, None)."""
    now = now or datetime.now()
    if m := re.search(r"\s+in\s+(.+?)$", text, re.I):
        if (seconds := parse_duration(m.group(1))) is not None:
            return text[:m.start()].strip(), seconds
    if m := re.search(r"\s+(?:at|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?:\s+(today|tonight|tomorrow))?$",
                      text, re.I):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        ampm = (m.group(3) or "").replace(".", "").lower()
        day = (m.group(4) or "").lower()
        if ampm == "pm" and hour < 12 or day == "tonight" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return text, None
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day == "tomorrow":
            when += timedelta(days=1)
        elif when <= now:
            # "at 7" when it's already 8 am means 7 pm; otherwise tomorrow
            when = when + timedelta(hours=12) if not ampm and hour < 12 and when + timedelta(hours=12) > now \
                else when + timedelta(days=1)
        return text[:m.start()].strip(), (when - now).total_seconds()
    if m := re.search(r"\s+tomorrow$", text, re.I):
        return text[:m.start()].strip(), (now.replace(hour=9, minute=0, second=0, microsecond=0)
                                          + timedelta(days=1) - now).total_seconds()
    return text, None


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_MON = r"(?P<mon>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


@dataclass
class EventWhen:
    title: str
    start: datetime | None             # None: no date or time was said
    minutes: int = 60
    all_day: bool = False
    explicit: bool = True              # date and time both said (nothing guessed)


def parse_event(text: str, now: datetime | None = None) -> EventWhen:
    """'lunch with Rahul tomorrow at 1pm for 90 minutes' -> title, start, length. A date with no
    time is all day; a time with no date is today (tomorrow once it's passed)."""
    now = now or datetime.now()
    t = f" {text.strip()} "
    day: datetime | None = None
    hour: int | None = None
    minute = 0
    minutes = 60
    guessed = False

    def cut(m: re.Match) -> None:
        nonlocal t
        t = t[:m.start()] + " " + t[m.end():]

    if m := re.search(r"\s+for\s+(?:an?\s+|one\s+)?(?:(\d+(?:\.\d+)?)\s*)?(hours?|hrs?|minutes?|mins?)\b", t, re.I):
        n = float(m.group(1)) if m.group(1) else 1.0
        minutes = int(n * (60 if m.group(2).lower().startswith("h") else 1))
        cut(m)
    elif m := re.search(r"\s+for\s+(?:half an hour|30 minutes)\b", t, re.I):
        minutes = 30
        cut(m)
    if m := re.search(r"\s+(?:at\s+)?(noon|midday|midnight)\b", t, re.I):
        hour = 0 if m.group(1).lower() == "midnight" else 12
        cut(m)
    elif m := re.search(r"\s+(?:at|@|from)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\b"
                        r"|\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", t, re.I):
        h, mm, ap = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
        hour, minute = int(h), int(mm or 0)
        ap = (ap or "").replace(".", "").lower()
        if ap == "pm" and hour < 12:
            hour += 12
        elif ap == "am" and hour == 12:
            hour = 0
        elif not ap and 1 <= hour <= 7:              # "at 3" means the afternoon
            hour += 12
        cut(m)
    if hour is None and (m := re.search(r"\s+(?:in the\s+|this\s+)?(morning|afternoon|evening|night)\b", t, re.I)):
        hour, guessed = {"morning": 9, "afternoon": 14, "evening": 18, "night": 20}[m.group(1).lower()], True
        cut(m)
    if m := re.search(r"\s+(?:on\s+)?(?:the\s+)?day after tomorrow\b", t, re.I):
        day = now + timedelta(days=2)
        cut(m)
    elif m := re.search(r"\s+(?:on\s+)?(today|tonight|tomorrow)\b", t, re.I):
        word = m.group(1).lower()
        day = now + timedelta(days=1 if word == "tomorrow" else 0)
        if word == "tonight" and hour is None:
            hour, guessed = 20, True
        cut(m)
    elif m := re.search(r"\s+(?:on\s+|this\s+|next\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
                        t, re.I):
        ahead = (_WEEKDAYS.index(m.group(1).lower()) - now.weekday()) % 7 or 7
        day = now + timedelta(days=ahead)
        cut(m)
    elif m := (re.search(rf"\s+(?:on\s+)?(?:the\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+{_MON}\b", t, re.I)
               or re.search(rf"\s+(?:on\s+)?{_MON}\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b", t, re.I)):
        d = int(m.group("d"))
        mon = next(i for i, name in enumerate(_MONTHS) if name.startswith(m.group("mon").lower()[:3])) + 1
        try:
            day = now.replace(month=mon, day=d)
            if day.date() < now.date():
                day = day.replace(year=now.year + 1)
        except ValueError:
            day = None
        cut(m)
    elif m := re.search(r"\s+on\s+the\s+(\d{1,2})(?:st|nd|rd|th)\b", t, re.I):
        d = int(m.group(1))
        try:
            day = now.replace(day=d)
            if day.date() < now.date():
                day = (day.replace(day=1) + timedelta(days=32)).replace(day=d)
        except ValueError:
            day = None
        cut(m)

    title = re.sub(r"\s+", " ", t).strip(" ,.")
    title = re.sub(r"^(?:called|named|titled|for)\s+", "", title, flags=re.I)
    title = title[:1].upper() + title[1:] if title else "Event"
    if day is None and hour is None:
        return EventWhen(title, None, minutes, explicit=False)
    if hour is None:
        start = (day or now).replace(hour=0, minute=0, second=0, microsecond=0)
        return EventWhen(title, start, 24 * 60, all_day=True, explicit=day is not None)
    start = (day or now).replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    if day is None and start <= now:
        start += timedelta(days=1)
    return EventWhen(title, start, minutes, explicit=not guessed)


_LEAD = re.compile(
    r"^(?:pencil in|block(?: out| off)?|add|put|schedule|book|create|make|set up|throw|stick|jot down|note down|"
    r"i have|i've got|plan|don't let me forget to|do not let me forget to|ping me to|nudge me to|remind me to|"
    r"remind me about)\s+(?:an?\s+|the\s+)?(?:(?:calendar\s+)?event|reminder|to-?do|todo|task)?:?\s*", re.I)
_TAIL = re.compile(r"\s*(?:,?\s*(?:add|put) it|(?:to|on|in|into|onto|for)\s+(?:my\s+|the\s+)?"
                   r"(?:calendar|to-?do list|to-?dos?|todos?|list|reminders))\s*$", re.I)


def strip_command(task: str) -> str:
    """The payload of a request Clef classified (no regex groups): 'pencil in dentist tomorrow at
    10am' -> 'dentist tomorrow at 10am'. Gemma is only asked when this leaves nothing."""
    return _TAIL.sub("", _LEAD.sub("", task.strip(), count=1)).strip(" ,.:")


async def _widget(ctx: Ctx, widget: str, action: str = "show", text: str | None = None,
                  seconds: float | None = None, **extra) -> str:
    if ctx.control is None:
        return "The notch isn't connected"
    result = await ctx.control.widget(widget, action, text=text, seconds=seconds, **extra)
    if not result.ok:
        raise WidgetFailure(result.summary)
    return result.summary


async def own_level(ctx: Ctx, kind: str, value: str) -> str | None:
    """Volume / brightness through Autm itself: its own control and the bar in the notch (no macOS
    overlay). None when the app can't (not connected, an output macOS controls, an external display):
    the caller then does it the macOS way."""
    if ctx.control is None:
        return None
    try:
        result = await ctx.control.widget(kind, "set", value=value)
    except Exception:
        return None
    return result.summary if result.ok else None


class WidgetFailure(Exception):
    """Swift couldn't do it (no access, nothing matched); the message says why."""


def _show(widget: str):
    async def run(ctx: Ctx) -> str:
        return await _widget(ctx, widget)
    return run


async def add_todo(ctx: Ctx) -> str:
    text = ctx.group("text") or strip_command(ctx.task) or await ctx.param("text", "the to-do item to add")
    return await _widget(ctx, "todos", "add", text=text)


async def complete_todo(ctx: Ctx) -> str:
    text = ctx.group("text") or await ctx.param("text", "the to-do item to check off")
    return await _widget(ctx, "todos", "complete", text=text)


async def _approved(ctx: Ctx, key: str, prompt: str, detail: str | None, guessed: bool) -> None:
    """Policy: account writes (Reminders, Calendar sync to your devices) ask first when anything
    was inferred: the intent came from Clef rather than an exact phrase, or a time was guessed."""
    if POLICY[key].confirm == "if_inferred" and (ctx.how != "rule" or guessed):
        if not await ctx.confirm(prompt, detail):
            raise WidgetFailure("Okay, I didn't add it")


async def add_reminder(ctx: Ctx) -> str:
    raw = ctx.group("text") or strip_command(ctx.task) or await ctx.param(
        "text", "what to be reminded about, with the time if said")
    if not raw:
        return "What should I remind you about?"
    text, seconds = parse_when(raw)
    when = f" at {(datetime.now() + timedelta(seconds=seconds)).strftime('%-I:%M %p')}" if seconds else ""
    await _approved(ctx, "add_reminder", f"Add a reminder: {text}{when}?", None, guessed=ctx.group("text") is None)
    return await _widget(ctx, "reminders", "add", text=text, seconds=seconds)


async def add_event(ctx: Ctx) -> str:
    raw = ctx.group("text") or strip_command(ctx.task) or await ctx.param(
        "text", "the event's name with its date and time as said")
    if not raw:
        return "What should I put on your calendar?"
    ev = parse_event(raw)
    if ev.start is None:
        answer = await ctx.ask(f"When is “{ev.title}”?", ["Today", "Tomorrow", "Monday"])
        ev = parse_event(f"{ev.title} {answer or ''}")
        if ev.start is None:
            return "Okay, I didn't add it"
        ev.explicit = True
    when = ev.start.strftime("%a %-d %b") + ("" if ev.all_day else ev.start.strftime(", %-I:%M %p"))
    await _approved(ctx, "add_event", f"Add “{ev.title}” to your calendar?", when,
                    guessed=not ev.explicit or ctx.group("text") is None)
    return await _widget(ctx, "calendar", "add", text=ev.title, at=ev.start.timestamp(),
                         minutes=ev.minutes, all_day=ev.all_day or None)


_DELETE_FILLER = re.compile(
    r"\b(?:delete|remove|erase|clear|cancel|wipe|get rid of|the|my|an?|this|that|event|events|meeting|meetings|"
    r"appointment|appointments|reminder|reminders|from|in|on|of|off|calendar|reminders list|please|for me|called|named|"
    r"current|ongoing|upcoming|now|right now|first|only|one|"
    r"today|tonight|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|next|this week|at \S+|"
    r"\d{1,2}(?::\d{2})?\s*(?:am|pm))(?:'s|’s)?(?=\W|$)",
    re.I)


async def delete_item(ctx: Ctx) -> str:
    """Delete one calendar event or reminder: Swift finds it, you pick it if there are several,
    and you always confirm with its title and time. Never "all of them" at once."""
    import json

    t = ctx.task
    if re.search(r"\b(?:all|every|everything)\b", t, re.I):
        raise WidgetFailure("I delete one at a time. Tell me which one")
    kind = "reminders" if re.search(r"\breminders?\b", t, re.I) else "calendar"
    title = ctx.args.get("title") or re.sub(r"\s+", " ", _DELETE_FILLER.sub(" ", t)).strip(" ,.'\"")
    day = None
    if kind == "calendar" and re.search(r"\b(?:today|tonight|tomorrow|monday|tuesday|wednesday|thursday|friday|"
                                        r"saturday|sunday|next|\d{1,2}(?:st|nd|rd|th)|\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", t, re.I):
        ev = parse_event(f"x {t}")
        day = ev.start.timestamp() if ev.start else None
    reply = await _widget(ctx, kind, "remove", text=title or None, at=day, value="find") or "[]"
    try:
        found = json.loads(reply)
    except json.JSONDecodeError:
        raise WidgetFailure(reply)
    if not found:
        what = f"“{title}”" if title else ("that reminder" if kind == "reminders" else "an event there")
        raise WidgetFailure(f"I couldn't find {what}")
    pick = found[0]
    if len(found) > 1:
        labels = [f"{f['title']} · {f['when']}" if f.get("when") else f["title"] for f in found[:4]]
        answer = await ctx.ask("Which one should I delete?", labels)
        if not answer or answer not in labels:
            raise WidgetFailure("Okay, I didn't delete anything")
        pick = found[labels.index(answer)]
    noun = "reminder" if kind == "reminders" else "event"
    if not await ctx.confirm(f"Delete the {noun} “{pick['title']}”?", pick.get("when") or None):
        raise WidgetFailure("Okay, I kept it")
    return await _widget(ctx, kind, "remove", value=pick["id"])


async def start_timer(ctx: Ctx) -> str:
    seconds = float(ctx.args["seconds"]) if ctx.args.get("seconds") else parse_duration(ctx.task)
    if seconds is None:
        answer = await ctx.ask("How long?", ["1 minute", "5 minutes", "10 minutes"])
        seconds = parse_duration(answer or "")
    if seconds is None:
        return "Okay, no timer"
    # "set a pasta timer for 10 minutes" -> "Pasta"
    label = ctx.args.get("label") or None
    if not label and (m := re.search(r"\b(?:a|an|the|my)\s+(?P<label>[a-z]+(?: [a-z]+)?)\s+timer\b", ctx.task, re.I)) \
            and not _DURATION.search(m.group("label")) and m.group("label").lower() not in _UNITS:
        label = m.group("label").capitalize()
    return await _widget(ctx, "timers", "start", text=label, seconds=seconds)


async def stop_timers(ctx: Ctx) -> str:
    return await _widget(ctx, "timers", "stop")


NOTCH = AppAdapter(
    name="Notch",
    bundle_ids=(),
    always=True,
    intents=[
        # never from the notch: deleting things on your calendar or in Reminders
        Intent("delete", "delete calendar events or reminders", delete_item, [
            r"^(?:delete|remove|erase|clear|cancel|wipe)\s+(?:all\s+)?(?:of\s+)?(?:my\s+|the\s+)?(?:[\w:'’-]+\s+){0,3}?"
            r"(?:calendar\s+)?(?:events?|meetings?|appointments?|reminders?|calendar|standup|call)\b.*$",
        ]),
        # changes first: "add milk to my to-dos" must not read as "show my to-dos"
        Intent("add_event", "add an event to my calendar", add_event, [
            r"^(?:add|put|schedule|create|book|set up|make)\s+(?P<text>.+?)\s+(?:to|on|in|into)\s+(?:my\s+|the\s+)?calendar$",
            r"^(?:schedule|book|set up)\s+(?:a\s+|an\s+)?(?P<text>(?:meeting|call|event|appointment|lunch|dinner|"
            r"session|sync|catch-?up|1:1|one on one|interview)\b.+)$",
            r"^(?:create|add|new)\s+(?:a\s+|an\s+)?(?:calendar\s+)?event:?\s+(?P<text>.+)$",
        ], spoken=True),
        Intent("add_todo", "add something to my to-do list", add_todo, [
            rf"^add (?P<text>.+?) to (?:my |the )?{_TODO}$",
            rf"^(?:new|add an?|create an?|make an?|put an?|add a new|create a new|make a new) (?:to-?do|todo|task)(?: item)?[:,]? (?:to |for |that says |saying )?(?P<text>.+)$",
            rf"^(?:put|stick|jot down|write down) (?P<text>.+?) (?:on|in|to) (?:my |the )?{_TODO}$",
        ], spoken=True),
        Intent("complete_todo", "check off a to-do", complete_todo, [
            rf"^(?:check|tick|cross) off (?P<text>.+?)(?: (?:on|from) (?:my |the )?{_TODO})?$",
            rf"^mark (?P<text>.+?) (?:as )?(?:done|complete|finished) (?:on|in) (?:my |the )?{_TODO}$",
        ], spoken=True),
        Intent("add_reminder", "remind me about something", add_reminder, [
            r"^remind me (?:to |about |that )?(?P<text>.+)$",
            r"^add (?P<text>.+?) to (?:my |the )?reminders$",
            r"^(?:set|create|add) a reminder (?:to |for |about )?(?P<text>.+)$",
        ], spoken=True),
        Intent("stop_timers", "stop my timers", stop_timers, [
            r"^(?:stop|cancel|clear|kill|delete|end) (?:the |my |all |all the |all my )?timers?$",
        ], spoken=True),
        Intent("start_timer", "start a timer", start_timer, [
            r"^(?:set|start|create|put on|make)(?: me)?(?: a| an| the)? .*?\btimer\b.*$",
            r"^timer (?:for )?.+$",
            r"^(?:\S+ ){0,3}timer for .+$",
        ], spoken=True),
        Intent("show_timers", "show my timers", _show("timers"), [
            r"^(?:show|check)(?: me)? (?:my |the )?timers?$",
            r"^how (?:much time|long)(?: is)? (?:left|remaining)(?: on (?:the |my )?timer)?$",
        ], spoken=True),
        # before show_system: "how much battery do my airpods have" is about the devices
        Intent("show_batteries", "show the battery of my AirPods, mouse, keyboard and other devices", _show("batteries"), [
            r"^(?:show|check|what(?:'s| is| are))(?: me)?(?: the| my)? (?:device |bluetooth )?batter(?:y|ies)(?: levels?)?(?: of (?:my )?devices)?$",
            r"^(?:how much )?(?:battery|charge) (?:do|does|is (?:left )?(?:on|in)) (?:my )?(?:airpods|headphones|mouse|keyboard|trackpad|earbuds)\b.*$",
            r"^how much (?:battery|charge) (?:do|does) (?:my )?(?:airpods|headphones|mouse|keyboard|trackpad|earbuds)\b.*$",
            r"^(?:what(?:'s| is) )?(?:my )?(?:airpods|headphones|mouse|keyboard|trackpad|earbuds)(?:'s)? (?:battery|charge)(?: level)?$",
            r"^(?:are|is) my (?:airpods|headphones|mouse|keyboard|trackpad) (?:charged|low|dying)\b.*$",
        ], spoken=True),
        Intent("show_weather", "show the weather", _show("weather"), [
            r"^(?:what(?:'s| is)|how(?:'s| is)) the weather\b.*$",
            r"^(?:show|check|get|tell)(?: me)? (?:the |today's )?(?:weather|forecast)\b.*$",
            r"^(?:the |today's )?(?:weather|forecast)(?: today| now| outside| like)?$",
            r"^(?:is it|will it|is it going to|it is going to) (?:rain|snow|be (?:hot|cold|sunny|warm))\b.*$",
            r"^how (?:hot|cold|warm) is it\b.*$",
            r"^(?:do i need|should i (?:take|bring)) an umbrella\b.*$",
        ], spoken=True),
        Intent("show_reminders", "show my reminders", _show("reminders"), [
            r"^(?:show|check|list|read|open)(?: me)? (?:my |the )?reminders$",
            r"^what are my reminders$",
            r"^(?:my )?reminders$",
        ], spoken=True),
        Intent("show_todos", "show my to-do list", _show("todos"), [
            rf"^(?:show|check|list|read|open)(?: me)? (?:my |the )?{_TODO}$",
            rf"^what(?:'s| is| are|'re) (?:on )?my {_TODO}$",
            rf"^(?:my )?{_TODO}$",
        ], spoken=True),
        Intent("show_calendar", "show my calendar", _show("calendar"), [
            r"^(?:show|check|see)(?: me)? (?:my |the )?(?:calendar|schedule|agenda)(?: for today| today)?$",
            r"^what(?:'s| is)(?: on)? my (?:calendar|schedule|agenda)(?: today| for today)?$",
            r"^what(?:'s| is) (?:on )?(?:for )?today$",
            r"^what do i have (?:on )?(?:today|going on today|this afternoon|this morning)$",
            r"^(?:what(?:'s| is) )?(?:my )?next (?:meeting|event|appointment)$",
            r"^(?:do i have )?any (?:more )?meetings(?: today)?$",
            r"^when(?:'s| is) my next (?:meeting|event|call)$",
        ], spoken=True),
        Intent("show_music", "show what's playing", _show("music"), [
            r"^what(?:'s| is) (?:playing|this song|the song)(?: now| right now)?$",
            r"^what song is (?:this|playing)$",
            r"^(?:who|which artist) (?:is )?(?:this|singing|sings this)$",
            r"^show (?:me )?(?:what'?s playing|the (?:music|player)|now playing)$",
            r"^now playing$",
        ], spoken=True),
        Intent("show_system", "show my Mac's battery, CPU and memory", _show("system"), [
            r"^how much (?:battery|memory|ram|disk(?: space)?|storage|space)(?: is| do i have)?(?: left| free| used| remaining)?$",
            r"^(?:what(?:'s| is) )?(?:my |the )?(?:battery|cpu|memory|ram)(?: level| usage| percentage| at)?$",
            r"^(?:show|check)(?: me)? (?:the |my )?(?:system|system stats|system status|cpu|battery|memory)(?: usage)?$",
            r"^system (?:stats|status|info)$",
            r"^how(?:'s| is) my (?:mac|battery|cpu)(?: doing)?$",
        ], spoken=True),
        Intent("show_usage", "show my AI usage and limits (Claude, Codex, Copilot)", _show("usage"), [
            r"^(?:show|check|what(?:'s| is| are))(?: me)?(?: my| the)? (?:ai |claude |codex |copilot |token )?"
            r"(?:usage|limits?|tokens?|spend(?:ing)?|credits)(?: today| this (?:week|month)| left)?$",
            r"^how much (?:claude|codex|copilot|ai)(?: code)?(?: have i| did i| i've| is)? (?:used|use|left|spent)\b.*$",
            r"^how many tokens\b.*$",
            r"^(?:claude|codex|copilot|ai)(?: code)? (?:usage|limits?)$",
        ], spoken=True),
        Intent("show_screentime", "show my screen time and which apps I used", _show("screentime"), [
            r"^(?:show|check|what(?:'s| is))(?: me)?(?: my| the)? screen ?time(?: today| this week)?$",
            r"^how much (?:screen ?time|time have i spent (?:on|in) (?:my |the )?(?:mac|computer|screen)|time did i spend (?:on|in) .+)\b.*$",
            r"^how long (?:have i been|was i) (?:on|using) (?:my |the )?(?:mac|computer|screen|laptop)\b.*$",
            r"^(?:which|what) apps? (?:did i use|have i used)(?: (?:the )?most)?\b.*$",
            r"^screen ?time$",
        ], spoken=True),
        Intent("show_coding", "show my AI coding sessions (Claude Code, Codex)", _show("coding"), [
            r"^(?:show|check|list)(?: me)?(?: my| the| all)?(?: current| running| active)? (?:ai )?(?:coding |claude(?: code)? |codex )?(?:sessions|agents)(?: (?:that are |which are )?(?:running|active|working))?$",
            r"^what(?:'s| is| are) (?:my )?(?:agents|claude(?: code)?|codex|coding agents?) (?:doing|working on|up to)\b.*$",
            r"^(?:which|what|how many) (?:coding )?(?:sessions|agents) are (?:running|active|open)\b.*$",
            r"^(?:is|are) (?:claude(?: code)?|codex|my agents?) (?:still )?(?:running|working|done|waiting)\b.*$",
        ], spoken=True),
        Intent("show_notices", "read my latest notification", _show("notices"), [
            r"^(?:tell me|read(?: me)?|show(?: me)?|what(?:'s| is| was| were)|check)(?: me)? (?:my |the )?(?:last|latest|recent|new|newest)"
            r" (?:notifications?|alerts?|notices?)(?: i got)?$",
            r"^(?:any|do i have any) (?:new )?(?:notifications?|alerts?)$",
            r"^(?:show|open|check)(?: me)? (?:my |the )?(?:notifications?|alerts)$",
            r"^what(?:'s| is) my (?:delivery|order|ride|cab|uber|zomato|swiggy) (?:status|eta)$",
        ], spoken=True),
        Intent("show_home", "show the notch dashboard", _show("home"), [
            r"^(?:show|open)(?: me)? (?:the |my )?(?:notch|dashboard|widgets|overview)$",
        ]),
    ],
)


@dataclass(frozen=True)
class Policy:
    """What an intent may touch, and what has to be in the request before Clef's pick counts.

    risk     read     shows something, changes nothing
             local    Autm's own lists and timers on this Mac (easy to undo)
             account  your Calendar / Reminders, synced to your other devices
             destructive  deletes something synced: always asks, with what it found
             never    refused outright
    confirm  never | if_inferred (ask when Clef picked it or a time was guessed)
    needs    a regex the request must match for a Clef pick to be acted on (the verb that makes
             it a change), so "what's on my calendar" can never become "add an event"
    """
    risk: str
    confirm: str = "never"
    needs: str | None = None


_ADD = r"\b(?:add|put|schedule|book|create|make|set up|new|jot|note down|throw|stick|pencil|block|plan)\b"
POLICY: dict[str, Policy] = {
    "delete": Policy("destructive", needs=r"\b(?:delete|remove|erase|clear|cancel|wipe|get rid)"),   # asks itself
    "add_event": Policy("account", "if_inferred", _ADD),
    "add_todo": Policy("local", needs=_ADD + r"|\b(?:to-?do|todo|list)\b"),
    "complete_todo": Policy("local", needs=r"\b(?:check|tick|cross|mark|done|finished|completed?)\b"),
    "add_reminder": Policy("account", "if_inferred", r"\bremind|\breminder|" + _ADD),
    "stop_timers": Policy("local", needs=r"\b(?:timer|timers|countdown|alarm|pomodoro)\b"),
    "start_timer": Policy("local", needs=r"\b(?:timer|countdown|minutes?|mins?|seconds?|hours?)\b"),
    "show_timers": Policy("read"), "show_weather": Policy("read"), "show_reminders": Policy("read"),
    "show_todos": Policy("read"), "show_calendar": Policy("read"), "show_music": Policy("read"),
    "show_system": Policy("read"), "show_usage": Policy("read"), "show_home": Policy("read"),
    "show_screentime": Policy("read"), "show_coding": Policy("read"), "show_batteries": Policy("read"),
    "show_notices": Policy("read"),
}


def match(task: str) -> tuple[Intent, re.Match] | None:
    """A notch widget request, checked before app rules ("show my calendar" isn't "open Calendar")."""
    for intent in NOTCH.intents:
        if m := intent.trigger(task):
            return intent, m
    return None
