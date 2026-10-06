"""The browser you use, even when it isn't in front: close a tab by its site ("close YouTube", "close the
YouTube tab in Dia"), close the current tab, open a private window, scroll, and pause or mute a video
playing in a tab. Chromium browsers and Dia take `execute … javascript`, Safari `do JavaScript`; when a
browser won't run JavaScript from Apple Events, the keys do it on the tab in front."""

from __future__ import annotations

import re

from ...agent import osa
from ..spec import Tool
from .common import Ctx, WidgetFailure
from .web import BROWSERS, SITE_NAMES, SITES

# bundle id -> AppleScript name, for the ones with a scripting dictionary (tabs, URL, JavaScript)
SCRIPTABLE = {"company.thebrowser.dia": "Dia", "com.google.chrome": "Google Chrome", "company.thebrowser.browser": "Arc",
              "com.brave.browser": "Brave Browser", "com.microsoft.edgemac": "Microsoft Edge", "com.apple.safari": "Safari"}
_BROWSER_WORDS = r"(?:browser|dia|safari|chrome|google chrome|arc|brave|edge|firefox)"
_SITE = SITE_NAMES                     # sites that aren't also apps ("close calendar" quits Calendar)
# "in YouTube", "in the YouTube tab that you have opened in Dia", "in my browser", "on the page"
SCOPE = re.compile(rf"(?:^|,?\s+)(?:in|on|from)\s+(?:the |my |this |that )?(?:{_SITE}|{_BROWSER_WORDS}|page)"
                   rf"(?:\s+(?:tab|page|video|browser|window|app))?(?:\s+(?:that|which)\s+(?:you|i)\s+(?:have\s+)?(?:opened|open)"
                   rf"(?:\s+(?:in|on)\s+(?:the |my )?\w+)?)?(?:\s+(?:in|on)\s+(?:the |my )?{_BROWSER_WORDS})?\s*,?\s*", re.I)


def scoped(task: str) -> tuple[str, bool]:
    """The request without where it happens, and whether it named the browser or a site in it:
    "in YouTube, play the second video" -> ("play the second video", True)."""
    out = SCOPE.sub(" ", task).strip(" ,")
    return (out, out != task.strip(" ,")) if out else (task, False)


async def running_browser(named: str | None = None) -> str | None:
    """The browser in front, else the named one, else the first running browser (Dia, Chrome... first)."""
    try:
        front = (await osa.run('tell application "System Events" to get bundle identifier of first process '
                               'whose frontmost is true')).lower()
    except osa.OsaError:
        front = ""
    if named:
        n = named.lower()
        for bid, name in SCRIPTABLE.items():
            if n in name.lower() or name.lower() in n:
                return bid
    if front in BROWSERS:
        return front
    try:
        running = (await osa.run('tell application "System Events" to get bundle identifier of every process '
                                 'whose background only is false')).lower()
    except osa.OsaError:
        return None
    return next((b for b in SCRIPTABLE if b in running), next((b for b in BROWSERS if b in running), None))


def _named(task: str) -> str | None:
    m = re.search(rf"\b(dia|safari|chrome|arc|brave|edge|firefox)\b", task, re.I)
    return m.group(1) if m else None


async def _activate(bid: str) -> None:
    await osa.run(f"tell application id {osa.quote(bid)} to activate")


async def js_in_tabs(bid: str, js: str, url_part: str | None = None, only_active: bool = False) -> str:
    """Run JavaScript in the browser's tabs (those whose URL contains `url_part`, or the active one);
    the results joined with commas. Raises OsaError when the browser won't run it."""
    app = SCRIPTABLE.get(bid)
    if app is None:
        raise osa.OsaError("not scriptable")
    q = osa.quote(js)
    if app == "Safari":
        if only_active or not url_part:
            return await osa.run(f'tell application "Safari" to do JavaScript {q} in front document')
        return await osa.run(f'''tell application "Safari"
set out to {{}}
repeat with w in windows
repeat with t in tabs of w
if URL of t contains {osa.quote(url_part)} then set end of out to (do JavaScript {q} in t)
end repeat
end repeat
return out as text
end tell''')
    if only_active or not url_part:
        return await osa.run(f'tell application "{app}" to execute (active tab of front window) javascript {q}')
    return await osa.run(f'''tell application "{app}"
set out to {{}}
repeat with w in windows
repeat with t in tabs of w
if URL of t contains {osa.quote(url_part)} then set end of out to (execute t javascript {q})
end repeat
end repeat
return out as text
end tell''')


def _site_key(name: str) -> str:
    """"youtube" -> "youtube.com", "gmail" -> "mail.google.com", "github" -> "github.com"."""
    n = name.lower().strip()
    return SITES.get(n, n if "." in n else n.replace(" ", ""))


async def close_site_tab(ctx: Ctx) -> str:
    site = ctx.group("site") or ""
    bid = await running_browser(_named(ctx.task))
    if not bid:
        raise WidgetFailure("No browser is open")
    app = SCRIPTABLE.get(bid)
    key = _site_key(site)
    if app:
        title = "name" if app == "Safari" else "title"
        try:
            n = await osa.run(f'''tell application "{app}"
set n to 0
repeat with w in windows
repeat with t in (reverse of (get every tab of w))
if (URL of t contains {osa.quote(key)}) or ({title} of t contains {osa.quote(site)}) then
close t
set n to n + 1
end if
end repeat
end repeat
return n
end tell''', timeout=8)
            count = int(n or 0)
            if count == 0:
                return f"No {site.title()} tab is open"
            return f"Closed the {site.title()} tab" if count == 1 else f"Closed {count} {site.title()} tabs"
        except (osa.OsaError, ValueError):
            pass
    # no scripting: close it if it's the tab in front
    title = await osa.run(f'tell application "System Events" to get name of front window of (first process whose bundle identifier is {osa.quote(bid)})')
    if site.lower() not in title.lower() or ctx.control is None:
        raise WidgetFailure(f"I couldn't find a {site.title()} tab in front")
    await ctx.control.key("cmd+w", app=bid)
    return f"Closed the {site.title()} tab"


async def close_current_tab(ctx: Ctx) -> str:
    bid = await running_browser(_named(ctx.task))
    if not bid:
        raise WidgetFailure("No browser is open")
    app = SCRIPTABLE.get(bid)
    try:
        if app == "Safari":
            await osa.run('tell application "Safari" to close current tab of front window')
        elif app:
            await osa.run(f'tell application "{app}" to close active tab of front window')
        else:
            raise osa.OsaError("not scriptable")
    except osa.OsaError:
        if ctx.control is None:
            raise WidgetFailure("I can't use the browser from here")
        await ctx.control.key("cmd+w", app=bid)
    return "Closed the tab"


async def private_window(ctx: Ctx) -> str:
    bid = await running_browser(_named(ctx.task))
    if not bid:
        from ...agent.rules import default_browser
        bid = default_browser().lower()
        await osa.run(f"tell application id {osa.quote(bid)} to activate")
    if ctx.control is None:
        raise WidgetFailure("I can't use the browser from here")
    await _activate(bid)
    await ctx.control.key("cmd+shift+n", app=bid)
    return "Opened a private window"


async def scroll(ctx: Ctx) -> str:
    up = bool(re.search(r"\bup\b|\btop\b", ctx.task, re.I))
    top = bool(re.search(r"\b(?:top|bottom|end|all the way)\b", ctx.task, re.I))
    bid = await running_browser(_named(ctx.task))
    if not bid:
        raise WidgetFailure("No browser is open")
    js = (f"window.scrollTo(0, {'0' if up else 'document.body.scrollHeight'}); 'ok'" if top
          else f"window.scrollBy(0, {'-' if up else ''}Math.round(innerHeight * 0.8)); 'ok'")
    try:
        await js_in_tabs(bid, js, only_active=True)
    except osa.OsaError:
        if ctx.control is None:
            raise WidgetFailure("I can't use the browser from here")
        await _activate(bid)
        await ctx.control.key(("home" if up else "end") if top else ("pageup" if up else "pagedown"), app=bid)
    return "Scrolled up" if up else "Scrolled down"


_PAUSE_JS = ("(function(){var n=0;document.querySelectorAll('video,audio').forEach(function(v){if(!v.paused){v.pause();n++}});"
             "return String(n)})()")
_PLAY_JS = ("(function(){var v=document.querySelector('video');if(!v)return '0';v.play();return '1'})()")


async def pause_browser_media() -> bool:
    """Pause whatever video or audio is playing in any tab of the running browsers. True if one was."""
    try:
        running = (await osa.run('tell application "System Events" to get bundle identifier of every process '
                                 'whose background only is false')).lower()
    except osa.OsaError:
        return False
    for bid in SCRIPTABLE:
        if bid not in running:
            continue
        try:
            out = await js_in_tabs(bid, _PAUSE_JS, url_part="://")
        except osa.OsaError:
            continue
        if any(x.strip() not in ("", "0") for x in out.split(",")):
            return True
    return False


async def video_mute(ctx: Ctx) -> str:
    """"mute the browser", "mute YouTube", "the YouTube is muted" / "unmute the video"."""
    unmute = bool(re.search(r"\bun-?mute|\bis muted\b|\bsound back\b|\bturn (?:the )?sound on\b", ctx.task, re.I))
    bid = await running_browser(_named(ctx.task))
    if not bid:
        raise WidgetFailure("No browser is open")
    js = ("(function(){var n=0;document.querySelectorAll('video,audio').forEach(function(v){v.muted=%s;if(!%s&&v.volume==0)v.volume=1;n++});"
          "return String(n)})()") % (("false", "false") if unmute else ("true", "true"))
    try:
        out = await js_in_tabs(bid, js, url_part="://")
        if any(x.strip() not in ("", "0") for x in out.split(",")):
            return "Unmuted the video" if unmute else "Muted the video"
    except osa.OsaError:
        pass
    if ctx.control is None:
        raise WidgetFailure("I can't use the browser from here")
    await _activate(bid)
    await ctx.control.key("m", app=bid)                       # YouTube's own mute key
    return "Unmuted the video" if unmute else "Muted the video"


_SITE_TAB = rf"(?P<site>{_SITE})"
TOOLS = [
    Tool("browser.close_site_tab", "close a site's tab in the browser (close YouTube, close the Gmail tab)", close_site_tab,
         risk="local", needs=r"\b(?:close|quit|shut|kill|exit|get rid of)\b", domain="tabs",
         triggers=[rf"^(?:close|quit|shut|kill|exit|get rid of)\s+(?:the |my |that |this )?{_SITE_TAB}(?:\s+(?:tab|tabs|page|video|website|site))?"
                   rf"(?:\s+(?:in|on|from)\s+(?:the |my )?(?:active |current )?(?:\w+ )?{_BROWSER_WORDS})?$"],
         examples=(["close youtube", "close the youtube tab", "quit the youtube tab in my browser", "close gmail in dia",
                    "close the github tab", "kill the youtube video tab", "shut the reddit tab", "close the youtube tab in the active browser"],
                   ["get rid of that youtube tab"])),
    Tool("browser.close_current_tab", "close the browser tab I'm on", close_current_tab, risk="local",
         needs=r"\b(?:close|quit|shut|kill)\b", domain="tabs",
         triggers=[r"^(?:close|quit|shut|kill)\s+(?:the |this |that |my )?(?:current |active |open |opened |front )?tab"
                   r"(?:\s+(?:that|which)\s+(?:i|is|you)\b.*|\s+(?:in|on)\s+(?:the |my )?(?:\w+ )?" + _BROWSER_WORDS + r")?$"],
         examples=(["close the current tab", "close the tab that is opened in browser", "close this tab in dia",
                    "close the current tab that I have", "close the active tab", "shut this tab", "close my tab", "close the open tab"],
                   ["I'm done with this tab, close it"])),
    Tool("browser.private_window", "open a private (incognito) browser window", private_window, risk="local",
         needs=r"\b(?:private|incognito|secret)\b", domain="tabs",
         triggers=[r"^(?:open|start|launch|new|go)\s+(?:an? |the |my )?(?:new )?(?:private|incognito)(?: mode| window| tab| browsing)?"
                   r"(?:\s+(?:in|on)\s+(?:the |my )?(?:\w+ )?" + _BROWSER_WORDS + r")?$",
                   r"^(?:open|start)\s+(?:an? )?(?:private|incognito)(?: window| mode)?,?\s+(?:in )?(?:my |the )?" + _BROWSER_WORDS + r"$",
                   r"^(?:open|start)\s+(?:a |an |the )?(?:private|incognito) (?:window|tab|mode)\b.*$",
                   r"^(?:go )?(?:incognito|private browsing)(?: mode)?$"],
         examples=(["open an incognito window", "open a private window in my browser", "incognito mode", "new private window",
                    "open incognito mode in chrome", "start private browsing", "open a private tab", "go incognito"],
                   ["I want to browse without history"])),
    Tool("browser.scroll", "scroll the page in the browser", scroll, risk="local", needs=r"\bscroll|\bpage (?:up|down)\b",
         domain="tabs",
         triggers=[r"^scroll(?: the)?(?: page| tab| browser| browser tab| video| it)?\s+(?:up|down|to the (?:top|bottom))(?: a bit| more)?"
                   r"(?:\s+(?:in|on)\s+(?:the |my )?(?:youtube|page|tab|browser tab|" + _BROWSER_WORDS[3:-1] + r"))?$",
                   r"^scroll (?:up|down) (?:the |my )?(?:youtube|page|browser|browser tab|tab)$"],
         examples=(["scroll down in youtube", "scroll down the browser tab", "scroll up in dia", "scroll to the bottom",
                    "scroll the page down", "scroll up a bit", "scroll down the page", "scroll to the top in the browser"],
                   ["go further down the page"])),
    Tool("media.video_mute", "mute or unmute the video playing in the browser", video_mute, risk="local",
         needs=r"\b(?:mute|unmute|muted|sound)\b", domain="media",
         triggers=[r"^(?:un)?mute (?:the |my |this )?(?:browser|youtube|video|youtube video|tab|" + _BROWSER_WORDS[3:-1] + r")\b.*$",
                   r"^(?:the )?(?:youtube|video|browser)(?: video)? is muted$",
                   r"^turn (?:the )?sound (?:on|back on) (?:in|on) (?:the )?(?:youtube|video|browser)$"],
         examples=(["mute the browser", "mute youtube", "unmute the video", "the youtube is muted", "mute the youtube video",
                    "unmute youtube", "mute this tab", "turn the sound on in the video"], ["the video has no sound"])),
]
