"""Teleprompter: Autm writes the script (Gemma, on this Mac), the notch scrolls it and follows
your voice. Swift owns the reading view; these tools load, start, pause and pace it."""

from __future__ import annotations

import re

from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg, widget


async def write(ctx: Ctx) -> str:
    topic = await arg(ctx, "topic", "what the script is about")
    if not topic:
        raise WidgetFailure("What should the script be about?")
    minutes = float(ctx.args.get("minutes") or 1)
    if m := re.search(r"(\d+(?:\.\d+)?)[\s-]*(min|minute|sec|second)", ctx.task, re.I):
        minutes = float(m.group(1)) / (60 if m.group(2).lower().startswith("sec") else 1)
    words = int(max(40, min(minutes * 140, 900)))           # ~140 spoken words a minute
    tone = ctx.args.get("tone") or "natural and warm"
    request = (f"Write a teleprompter script about: {topic}.\nAbout {words} words, to be read aloud in {minutes:g} "
               f"minute{'s' if minutes != 1 else ''}. Tone: {tone}." +
               (f" Audience: {ctx.args['audience']}." if ctx.args.get("audience") else ""))
    await ctx.progress("Writing your script")
    text = (await ctx.gemma.generate("script", request, max_tokens=min(1400, int(words * 2)))).text.strip()
    if not text:
        raise WidgetFailure("I couldn't write that script")
    await widget(ctx, "prompter", "load", text=text)
    if re.search(r"\b(?:start|roll|run|turn (?:it |the (?:tele)?prompter )?on|on with (?:it|that))\b", ctx.task, re.I):
        await widget(ctx, "prompter", "start")              # "…and turn the teleprompter on with that"
        return f"Your script is ready and rolling: {len(text.split())} words"
    return f"Your script is ready: {len(text.split())} words, about {max(1, round(len(text.split()) / 140))} min"


def _action(action: str, said: str):
    async def run(ctx: Ctx) -> str:
        value = None
        if action == "speed":
            t = ctx.task.lower()
            value = str(ctx.args.get("wpm") or ("faster" if re.search(r"\b(?:faster|speed up|quicker)\b", t)
                                                else "slower" if re.search(r"\b(?:slower|slow down)\b", t) else ""))
            if m := re.search(r"(\d{2,3})\s*(?:wpm|words)", t):
                value = m.group(1)
        if action == "set":
            value = "off" if re.search(r"\b(?:off|stop|don't|dont|without)\b", ctx.task, re.I) else "on"
        await widget(ctx, "prompter", action, value=value or None)
        return said
    return run


TOOLS = [
    Tool("prompter.write", "write a teleprompter script for me", write,
         [Param("topic", description="what the script is about", required=True),
          Param("minutes", "number", "how long it should take to read aloud"),
          Param("tone", description="how it should sound: casual, formal, energetic..."),
          Param("audience", description="who it's for")],
         risk="local", needs=r"\b(?:script|teleprompter|prompter|speech|intro|talk|pitch|voiceover)",
         triggers=[r"^(?:write|make|draft|create) (?:me )?(?:a |an )?(?:\d+(?:\.\d+)?[ -]?(?:min(?:ute)?s?|sec(?:ond)?s?) )?(?:short |quick )?(?:teleprompter |youtube |video )?(?:script|speech|intro|pitch|voiceover|talk)(?: for (?:the )?(?:tele)?prompter)? (?:about|on|for) (?P<topic>.+)$"],
         examples=(["write a teleprompter script about Autm", "write me a 1 minute intro about my startup",
                    "draft a 2 minute speech about climate for the teleprompter", "make a pitch script for our app",
                    "write a youtube intro about notch apps", "create a voiceover script about the launch",
                    "write a short talk about productivity for the prompter", "script a 30 second ad for Autm"],
                   ["I need something to read on camera about our new feature", "prep my lines for the demo video"]),
         spoken=True),
    Tool("prompter.start", "start the teleprompter", _action("start", "Teleprompter running"), risk="local",
         needs=r"\b(?:start|begin|go|roll|play|resume)",
         triggers=[r"^(?:start|begin|roll|play|resume|open) (?:the )?(?:tele)?prompter$"],
         examples=(["start the teleprompter", "begin the prompter", "roll the teleprompter", "open the teleprompter",
                    "resume the prompter", "start prompting", "play the teleprompter", "teleprompter go"],
                   ["I'm ready to read, go"])),
    Tool("prompter.pause", "pause the teleprompter", _action("pause", "Teleprompter paused"), risk="local",
         needs=r"\b(?:pause|stop|hold|wait)",
         triggers=[r"^(?:pause|stop|hold) (?:the )?(?:tele)?prompter$"],
         examples=(["pause the teleprompter", "stop the prompter", "hold the teleprompter", "pause prompting",
                    "teleprompter stop", "wait, pause the script", "stop scrolling", "pause the script"], ["hang on a second"])),
    Tool("prompter.restart", "start the teleprompter script from the top", _action("restart", "Back to the top"),
         risk="local", needs=r"\b(?:restart|top|beginning|again|over)",
         triggers=[r"^(?:restart|rewind) (?:the )?(?:tele)?prompter$", r"^(?:back to|from) the (?:top|beginning)$"],
         examples=(["restart the teleprompter", "from the top", "back to the beginning", "start the script over",
                    "rewind the prompter", "again from the start", "restart the script", "go back to the top"],
                   ["let's take it again"])),
    Tool("prompter.speed", "make the teleprompter faster or slower", _action("speed", "Speed changed"),
         [Param("wpm", "integer", "words per minute, if a number was said")], risk="local",
         needs=r"\b(?:faster|slower|speed|wpm|quicker|slow down)",
         triggers=[r"^(?:make )?(?:the )?(?:tele)?prompter (?:faster|slower)$", r"^(?:speed up|slow down) (?:the )?(?:tele)?prompter$",
                   r"^(?:set )?(?:the )?(?:tele)?prompter (?:to |speed (?:to )?)(?P<wpm>\d{2,3})(?: wpm| words a minute)?$"],
         examples=(["faster", "slow down", "make the prompter slower", "speed up the teleprompter", "teleprompter to 160",
                    "set the prompter speed to 120 wpm", "a bit slower please", "speed it up"], ["you're going too fast"])),
    Tool("prompter.follow_voice", "make the teleprompter follow my voice (or not)", _action("set", "Done"), risk="local",
         needs=r"\b(?:voice|follow|listen)",
         triggers=[r"^(?:turn )?(?:on|off) (?:voice follow|follow(?:ing)? my voice)$",
                   r"^(?:follow|stop following) my voice$"],
         examples=(["follow my voice", "stop following my voice", "turn on voice follow", "turn off follow my voice",
                    "scroll with my voice", "don't follow my voice", "listen to me while I read", "voice follow off"],
                   ["just scroll at a steady speed"])),
]
