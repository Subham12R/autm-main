"""Calendar, reminders, to-dos and timers beyond the basics: agenda for a day, moving an event,
checking off reminders, starring and removing to-dos, pausing timers, Pomodoro, stopwatch."""

from __future__ import annotations

import re

from ...agent.apps.notch import parse_duration, parse_event, strip_command
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg, widget


async def agenda(ctx: Ctx) -> str:
    when = ctx.args.get("day") or ctx.task
    ev = parse_event(f"x {when}")
    at = ev.start.timestamp() if ev.start else None
    return await widget(ctx, "calendar", "show", at=at)


_VAGUE = re.compile(r"^(?:the |my |this |that )?(?:event|meeting|appointment|it|thing|call|one)s?$", re.I)


async def move_event(ctx: Ctx) -> str:
    import json
    title = (ctx.args.get("title") or "").strip()
    if not title or _VAGUE.match(title):                    # "move the event from today's calendar": which one?
        day_ev = parse_event(f"x {ctx.task}")
        reply = await widget(ctx, "calendar", "remove", at=day_ev.start.timestamp() if day_ev.start else None, value="find")
        try:
            found = json.loads(reply)
        except json.JSONDecodeError:
            raise WidgetFailure(reply)
        if not found:
            raise WidgetFailure("I don't see an event to move")
        labels = [f"{f['title']} · {f['when']}" if f.get("when") else f["title"] for f in found[:4]]
        pick = found[0] if len(found) == 1 else None
        if pick is None:
            answer = await ctx.ask("Which event?", labels)
            if answer not in labels:
                raise WidgetFailure("Okay, I left your calendar as it was")
            pick = found[labels.index(answer)]
        title = pick["title"]
    # the new time has to be said ("… to friday at 3"); "from today's" is where it is, not where it goes
    m = re.search(r"\b(?:to|until|till)\s+(?P<when>.+)$", ctx.task, re.I)
    when = ctx.args.get("new_time") if m else None
    when = when or (m.group("when") if m else None)
    if not when or (ev := parse_event(f"x {when}")).start is None:
        answer = await ctx.ask(f"When should “{title}” move to?", ["Tomorrow", "Next week"])
        ev = parse_event(f"x {answer}") if answer else None
        if ev is None or ev.start is None:
            raise WidgetFailure("Okay, I left it where it was")
    detail = ev.start.strftime("%a %-d %b") + ("" if ev.all_day else ev.start.strftime(", %-I:%M %p"))
    if not await ctx.confirm(f"Move “{title}”?", detail):          # moving touches your synced calendar
        raise WidgetFailure("Okay, I left it where it was")
    return await widget(ctx, "calendar", "move", text=title, at=ev.start.timestamp())


async def complete_reminder(ctx: Ctx) -> str:
    title = ctx.args.get("title") or strip_command(re.sub(r"^(?:check off|tick off|complete|mark)\s+(?:the\s+)?reminders?\s*(?:to\s+)?", "", ctx.task, flags=re.I))
    if not title:
        title = await arg(ctx, "title", "the reminder to check off")
    return await widget(ctx, "reminders", "complete", text=title)


async def star_todo(ctx: Ctx) -> str:
    text = await arg(ctx, "text", "the to-do to star")
    return await widget(ctx, "todos", "star", text=text)


async def remove_todo(ctx: Ctx) -> str:
    text = await arg(ctx, "text", "the to-do to remove")
    if not text:
        raise WidgetFailure("Which to-do?")
    if not await ctx.confirm(f"Remove “{text}” from your to-dos?", None):
        raise WidgetFailure("Okay, I kept it")
    return await widget(ctx, "todos", "remove", text=text)


async def pause_timer(ctx: Ctx) -> str:
    resume = bool(re.search(r"\b(?:resume|continue|unpause|start again)\b", ctx.task, re.I))
    return await widget(ctx, "timers", "resume" if resume else "pause", text=ctx.args.get("label"))


async def pomodoro(ctx: Ctx) -> str:
    work = int(ctx.args.get("work_minutes") or (parse_duration(ctx.task) or 1500) / 60)
    rest = int(ctx.args.get("break_minutes") or 5)
    return await widget(ctx, "timers", "start", seconds=work * 60, minutes=rest, value="pomodoro", text="Focus")


async def stopwatch(ctx: Ctx) -> str:
    stop = bool(re.search(r"\b(?:stop|end|finish|how long)\b", ctx.task, re.I))
    return await widget(ctx, "timers", "stop" if stop else "start", value="stopwatch", text="Stopwatch")


TOOLS = [
    Tool("calendar.agenda", "show my calendar for a particular day", agenda,
         [Param("day", description="the day as said: today, tomorrow, friday, oct 12")], risk="read",
         triggers=[r"^what(?:'s| is| do i have)(?: on)?(?: my calendar)? (?:on |for )?(?P<day>tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|the \d{1,2}(?:st|nd|rd|th)?)\b.*$",
                   r"^(?:show|check)(?: me)? (?:my )?(?:calendar|schedule|agenda) (?:for |on )(?P<day>.+)$"],
         examples=(["what do I have tomorrow", "show my calendar for friday", "what's on monday", "agenda for the 12th",
                    "check my schedule on thursday", "what's on tomorrow", "am I busy on saturday", "my day on wednesday"],
                   ["anything planned for the weekend", "how does next tuesday look"]), spoken=True),
    Tool("calendar.move_event", "move an event on my calendar to another time", move_event,
         [Param("title", description="the event to move, as named", required=True),
          Param("new_time", description="the new date and time as said", required=True)],
         risk="account", needs=r"\b(?:move|reschedule|push|shift|change)",     # asks itself, with the new time
         triggers=[r"^(?:move|reschedule|push|shift) (?:my |the )?(?!(?:brightness|volume|window|app|file|mouse)\b)(?P<title>.+?) "
                   r"(?:to|until) (?P<new_time>(?:.*\d.*|.*\b(?:today|tonight|tomorrow|morning|afternoon|evening|noon|"
                   r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|next week|later)\b.*))$"],
         examples=(["move my 3pm to 4", "reschedule the dentist to friday", "push standup to 10:30",
                    "move design review to tomorrow at 2", "shift lunch with Rahul to 1pm", "reschedule gym to tonight",
                    "move the call with mom to sunday", "push my 1:1 with Kabir to 4"],
                   ["can the team sync happen at 5 instead", "bump the interview to next week"]), spoken=True),
    Tool("reminders.complete", "check off a reminder", complete_reminder,
         [Param("title", description="the reminder to check off", required=True)],
         risk="account", confirm="if_inferred", needs=r"\b(?:check|tick|done|complete|finished|mark)",
         triggers=[r"^(?:check off|tick off|complete) (?:the |my )?reminder (?:to )?(?P<title>.+)$",
                   r"^mark (?:the |my )?reminder (?:to )?(?P<title>.+?) (?:as )?done$"],
         examples=(["check off the reminder to call the bank", "complete my reminder to pay rent",
                    "tick off the reminder about laundry", "mark the reminder to water plants done",
                    "reminder to book flights is done", "I did the reminder about the passport",
                    "complete reminder buy milk", "check off reminder email the landlord"],
                   ["the bank call is done, clear that reminder"]), spoken=True),
    Tool("todos.star", "star a to-do so it stays on top", star_todo,
         [Param("text", description="the to-do to star", required=True)], risk="local", needs=r"\b(?:star|pin|important|priority)",
         triggers=[r"^(?:star|pin) (?:the )?(?:to-?do )?(?P<text>.+?)(?: (?:on|in) (?:my )?to-?dos?)?$"],
         examples=(["star buy milk", "pin the slides to-do", "mark finish the slides as important", "star renew passport",
                    "make book flights a priority", "pin call the bank", "star the landlord email", "important: pay rent"],
                   ["put the passport one at the top"]), spoken=True),
    Tool("todos.remove", "remove a to-do from the list", remove_todo,
         [Param("text", description="the to-do to remove", required=True)], risk="local",     # asks itself
         needs=r"\b(?:remove|delete|drop|get rid|clear)",
         triggers=[r"^(?:remove|delete|drop) (?P<text>.+?) from (?:my |the )?to-?dos?(?: list)?$"],
         examples=(["remove buy milk from my todos", "delete the laundry to-do", "drop renew passport from my list",
                    "get rid of the slides to-do", "remove call the bank from to-dos", "delete pay rent from my list",
                    "clear the plants to-do", "remove book flights from my to-do list"],
                   ["I don't need the landlord one anymore"]), spoken=True),
    Tool("timer.pause", "pause or resume a timer", pause_timer,
         [Param("label", description="which timer, if named")], risk="local",
         needs=r"\b(?:timer|timers|countdown|clock|pomodoro|focus)\b",            # "pause the music" isn't a timer
         triggers=[r"^(?:pause|hold|resume|continue|unpause) (?:the |my )?(?:(?P<label>\w+) )?timers?$"],
         examples=(["pause the timer", "resume the timer", "pause the pasta timer", "hold my timer", "continue the timer",
                    "unpause the timer", "pause my focus timer", "resume pasta timer"], ["freeze the countdown for a sec"]),
         spoken=True),
    Tool("timer.pomodoro", "start a Pomodoro: focus, then a short break", pomodoro,
         [Param("work_minutes", "integer", "focus length in minutes (25 if not said)"),
          Param("break_minutes", "integer", "break length in minutes (5 if not said)")],
         risk="local", needs=r"\b(?:pomodoro|focus|deep work)",
         triggers=[r"^(?:start|begin|set)? ?(?:a |an )?pomodoro\b.*$", r"^(?:start|begin) (?:a )?(?:focus|deep work) session\b.*$"],
         examples=(["start a pomodoro", "pomodoro", "start a focus session", "begin a 50 minute pomodoro",
                    "pomodoro with 10 minute breaks", "start deep work session", "let's do a pomodoro", "set a pomodoro"],
                   ["time my focus in sprints with breaks"]), spoken=True),
    Tool("timer.stopwatch", "start or stop a stopwatch", stopwatch, risk="local", needs=r"\bstopwatch|time (?:me|this)\b",
         triggers=[r"^(?:start|stop|begin|end)? ?(?:the |a )?stopwatch$", r"^time (?:me|this)$"],
         examples=(["start a stopwatch", "stop the stopwatch", "stopwatch", "time me", "begin the stopwatch",
                    "end the stopwatch", "start stopwatch now", "time this"], ["count up from now"]), spoken=True),
]
