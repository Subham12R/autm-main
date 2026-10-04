"""Tools backed by the agent's own skills: apps, screen (eyes), typing and writing, answers, the
terminal. They call the loop's handlers through `ctx.skill`, so behavior stays identical."""

from __future__ import annotations

import re

from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg


def _skill(name: str, **fixed):
    async def run(ctx: Ctx) -> str:
        if ctx.skill is None:
            raise WidgetFailure("That isn't available here")
        return await ctx.skill(name, {**fixed, **ctx.args})
    return run


async def look(ctx: Ctx) -> str:
    """Screen questions keep the user's own wording as the question for the eyes."""
    if ctx.skill is None:
        raise WidgetFailure("That isn't available here")
    ctx.speak = True
    return await ctx.skill("look", {})


async def click_text(ctx: Ctx) -> str:
    text = await arg(ctx, "text", "the words on screen to click")
    if not text:
        raise WidgetFailure("What should I click?")
    return await ctx.skill("click_seen", {"text": text})


async def answer(ctx: Ctx) -> str:
    out = (await ctx.gemma.generate("chat", f"Question: {ctx.task}", max_tokens=200)).text.strip()
    ctx.speak = True
    return out or "I don't have an answer for that"


TOOLS = [
    Tool("app.open", "open an app", _skill("open_app"),
         [Param("name", description="the app's name", required=True)], risk="local", needs=r"\b(?:open|launch|start|bring up|switch)",
         examples=(["open safari", "launch spotify", "bring up notes", "start xcode", "switch to slack", "open whatsapp",
                    "fire up chrome", "open the calendar app"], ["get me into figma"])),
    Tool("app.quit", "quit an app", _skill("quit_app"),
         [Param("name", description="the app's name")], risk="local", needs=r"\b(?:quit|close|exit|kill)",
         examples=(["quit spotify", "close slack", "exit chrome", "quit this app", "close safari", "kill zoom",
                    "quit xcode", "close the app"], ["shut down discord for me"])),
    Tool("app.hide", "hide an app", _skill("hide_app"),
         [Param("name", description="the app's name")], risk="local", needs=r"\b(?:hide|minimi[sz]e)",
         examples=(["hide slack", "hide this app", "minimize chrome", "hide spotify", "hide safari", "hide the app",
                    "minimize whatsapp", "hide xcode"], ["get slack out of the way"])),
    Tool("screen.look", "look at the screen and answer about it (describe, read, explain, summarize)", look,
         risk="read", needs=r"\b(?:screen|this|that|it|page|window|error|article|email|chart)\b",
         examples=(["what's on my screen", "explain this error", "summarize this article", "read what this says",
                    "what am I looking at", "describe the screen", "what does this chart show", "summarize this page"],
                   ["I just opened a PDF, what's it about", "make sense of this dialog for me"]), spoken=True),
    Tool("screen.click_text", "click some text I can see on screen", click_text,
         [Param("text", description="the words on screen to click", required=True)], risk="local", needs=r"\b(?:click|press|tap)",
         examples=(["click export as pdf", "press the blue continue button", "click where it says sign in",
                    "tap the settings link", "click accept", "click the second result", "press next", "click on download"],
                   ["hit the thing that says save draft"])),
    Tool("text.compose", "write text for me into the app I'm in", _skill("compose_text"), risk="local",
         needs=r"\b(?:write|draft|compose|reply|type a|respond)",
         examples=(["write a reply saying I'll be late", "draft an email to Priya about the meeting", "write a thank you note",
                    "compose a tweet about the launch", "reply that I agree", "write a short bio", "type a birthday wish",
                    "draft a polite no"], ["say something nice back to her"])),
    Tool("text.type", "type exactly what I say", _skill("type_text"),
         [Param("text", description="the exact text to type", required=True)], risk="local", needs=r"\btype\b",
         examples=(["type hello world", "type 'see you soon'", "type my email", "type ok", "type thanks!",
                    "type the word done", "type 42", "type on my way"], ["put 'brb' in there"])),
    Tool("terminal.ask", "answer a question about files or the computer with a safe command", _skill("terminal"),
         risk="read", needs=r"\b(?:how (?:big|much|many)|disk|folder|files?|process|ip|git|size|largest|running)",
         examples=(["how big is my downloads folder", "how much disk space do I have", "which process uses the most memory",
                    "what's my ip address", "run git status", "how many files are on my desktop", "largest files in documents",
                    "show the last five commits"], ["is my downloads folder getting huge"])),
    Tool("answer.chat", "answer a general question in words (no action)", answer, risk="read",
         triggers=[r"^(?:so |hey |hi |hello |yo |oh |ok(?:ay)? )*(?:how(?:'s| is| are)? (?:it going|you(?: doing)?|things|everything|"
                   r"your day|life)|how it'?s going|what'?s up|who are you|what (?:can|do) you do|what are you|"
                   r"thank(?:s| you)(?: so much)?|good (?:morning|night|evening|afternoon)|hi|hello|hey)(?: autm| autumn| there)?[.!?]*$"],
         needs=r"^(?:what|who|why|how|when|where|which|explain|tell me|define|is|are|can|does|do)\b",
         examples=(["what is the capital of france", "explain how a notch works", "why is the sky blue",
                    "who wrote hamlet", "define entropy", "how do magnets work", "tell me a fun fact", "what's 15% of 80"],
                   ["give me a quick primer on black holes"]), spoken=True),
]
