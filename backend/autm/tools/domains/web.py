"""The web in any browser (Dia, Safari, Chrome, Arc...): open a site, search, YouTube. Opens in the
browser you named, else the one in front, else your default browser. Plus Wi-Fi and hiding apps."""

from __future__ import annotations

import asyncio
import re
from urllib.parse import quote_plus

from ...agent import osa
from ...agent.rules import AppIndex, default_browser
from ..spec import Param, Tool
from .common import Ctx, WidgetFailure, arg

SITES = {"google sheets": "sheets.google.com", "sheets": "sheets.google.com", "google docs": "docs.google.com",
         "docs": "docs.google.com", "youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com", "github": "github.com",
         "twitter": "x.com", "x": "x.com", "reddit": "reddit.com", "linkedin": "linkedin.com", "instagram": "instagram.com",
         "netflix": "netflix.com", "amazon": "amazon.in", "chatgpt": "chatgpt.com", "claude": "claude.ai",
         "notion": "notion.so", "figma": "figma.com", "spotify web": "open.spotify.com", "wikipedia": "wikipedia.org",
         "stack overflow": "stackoverflow.com", "hacker news": "news.ycombinator.com", "maps": "maps.google.com",
         "google maps": "maps.google.com", "drive": "drive.google.com", "google drive": "drive.google.com",
         "calendar": "calendar.google.com", "whatsapp web": "web.whatsapp.com", "youtube music": "music.youtube.com"}
# names that are also apps ("open notion", "open calendar") stay with the apps
APP_LIKE = {"calendar", "maps", "notion", "figma", "claude", "chatgpt", "x", "drive", "spotify web", "amazon"}
SITE_NAMES = "|".join(sorted((re.escape(s) for s in SITES if s not in APP_LIKE), key=len, reverse=True))
BROWSERS = {"com.apple.safari", "com.google.chrome", "company.thebrowser.browser", "company.thebrowser.dia",
            "com.brave.browser", "com.microsoft.edgemac", "org.mozilla.firefox", "com.kagi.kagimacos",
            "app.zen-browser.zen", "com.vivaldi.vivaldi", "com.operasoftware.opera"}
_apps: AppIndex | None = None


async def _browser(named: str | None) -> str:
    global _apps
    if named:
        _apps = _apps or AppIndex()
        if found := _apps.find(named):
            return found[1]
    front = await osa.run('tell application "System Events" to get bundle identifier of first process whose frontmost is true')
    return front if front.lower() in BROWSERS else default_browser()


async def _open(url: str, browser: str) -> None:
    p = await asyncio.create_subprocess_exec("/usr/bin/open", "-b", browser, url,
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(p.communicate(), 10)
    if p.returncode != 0:
        raise WidgetFailure("I couldn't open that in your browser")


def _url(site: str) -> str:
    s = site.strip().lower().strip(".")
    s = SITES.get(s, s)
    if " " in s or "." not in s:
        s = s.replace(" ", "") + ".com"
    return s if s.startswith("http") else "https://" + s


async def web_open(ctx: Ctx) -> str:
    site = await arg(ctx, "site", "the website or address to open")
    if not site:
        raise WidgetFailure("Which site?")
    browser = await _browser(ctx.args.get("browser"))
    url = _url(site)
    await _open(url, browser)
    return f"Opened {url.split('//', 1)[1]}"


async def web_search(ctx: Ctx) -> str:
    query = await arg(ctx, "query", "what to search the web for")
    if not query:
        raise WidgetFailure("What should I search for?")
    await _open(f"https://www.google.com/search?q={quote_plus(query)}", await _browser(ctx.args.get("browser")))
    return f"Searching for {query}"


async def youtube_search(ctx: Ctx) -> str:
    query = await arg(ctx, "query", "what to look for on YouTube")
    if not query:
        raise WidgetFailure("What should I look for on YouTube?")
    query = re.sub(r"^(?:a|an|some|me)\s+", "", query.strip(), flags=re.I)
    await _open(f"https://www.youtube.com/results?search_query={quote_plus(query)}", await _browser(ctx.args.get("browser")))
    return f"Looking for {query} on YouTube"


async def _github_user() -> str | None:
    for cmd in (["/usr/bin/git", "config", "--global", "github.user"], ["/opt/homebrew/bin/gh", "api", "user", "-q", ".login"]):
        try:
            p = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _ = await asyncio.wait_for(p.communicate(), 5)
        except (OSError, TimeoutError):
            continue
        if p.returncode == 0 and (user := out.decode().strip()):
            return user
    return None


async def github(ctx: Ctx) -> str:
    """Your repositories, pull requests (yours, or waiting on your review), issues or notifications."""
    t = ctx.task.lower()
    if re.search(r"\b(?:review|reviewed|reviewing)\b", t):
        url, said = "https://github.com/pulls/review-requested", "Pull requests waiting for your review"
    elif re.search(r"\b(?:prs?|pull|push requests?)\b", t):
        url, said = "https://github.com/pulls", "Your pull requests"
    elif re.search(r"\bissues?\b", t):
        url, said = "https://github.com/issues", "Your issues"
    elif re.search(r"\bnotifications?\b", t):
        url, said = "https://github.com/notifications", "Your GitHub notifications"
    else:
        user = await _github_user()
        url = f"https://github.com/{user}?tab=repositories" if user else "https://github.com/dashboard"
        said = "Your repositories"
    await _open(url, await _browser(ctx.args.get("browser")))
    return said


# MARK: Mac

async def _wifi_device() -> str:
    p = await asyncio.create_subprocess_exec("/usr/sbin/networksetup", "-listallhardwareports",
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await p.communicate()
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s*\nDevice: (\w+)", out.decode())
    return m.group(1) if m else "en0"


async def wifi(ctx: Ctx) -> str:
    dev = await _wifi_device()
    if re.search(r"\b(?:is|status|connected|which)\b", ctx.task, re.I) and not re.search(r"\b(?:turn|switch)\b", ctx.task, re.I):
        p = await asyncio.create_subprocess_exec("/usr/sbin/networksetup", "-getairportpower", dev,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await p.communicate()
        return "Wi-Fi is on" if out.decode().strip().endswith("On") else "Wi-Fi is off"
    on = ctx.args.get("on")
    on = (str(on).lower() not in ("false", "off", "0")) if on is not None else \
        not re.search(r"\b(?:off|disable|disconnect|stop)\b", ctx.task, re.I)
    p = await asyncio.create_subprocess_exec("/usr/sbin/networksetup", "-setairportpower", dev, "on" if on else "off",
                                             stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await p.communicate()
    if p.returncode != 0:
        raise WidgetFailure("macOS didn't let me change Wi-Fi")
    return "Wi-Fi on" if on else "Wi-Fi off"


async def hide_all(ctx: Ctx) -> str:
    """Show the desktop: every app hidden (they come back from the Dock or ⌘Tab)."""
    keep_front = bool(re.search(r"\b(?:other|others|except|but this|but the)\b", ctx.task, re.I))
    script = ('tell application "System Events"\n'
              ' set visible of every process whose visible is true and frontmost is false to false\n'
              + ('' if keep_front else ' set visible of (first process whose frontmost is true) to false\n') +
              'end tell')
    await osa.run(script)
    return "Hid the other apps" if keep_front else "Hid every app"


TOOLS = [
    Tool("web.open", "open a website in the browser", web_open,
         [Param("site", description="the site or address, e.g. youtube, github.com", required=True),
          Param("browser", description="the browser, if named")], risk="local", needs=r"\b(?:open|go to|load|visit|take me to|pull up)",
         triggers=[rf"^(?:open|go to|go back to|back to|load|visit|take me to|pull up) (?:the |my )?(?P<site>{SITE_NAMES}|[\w-]+\.[a-z]{{2,}}(?:/\S*)?)"
                   rf"(?: (?:website|site|page|home ?page|home))?(?: (?:in|on|with) (?:my |the )?(?P<browser>[\w ]+?))?$"],
         examples=(["open youtube in safari", "go to github.com", "open gmail", "take me to reddit", "open youtube in my browser",
                    "visit wikipedia", "load hacker news", "open chatgpt in dia"], ["pull up my inbox on the web"]), spoken=False),
    Tool("web.search", "search the web for something", web_search,
         [Param("query", description="what to search for", required=True), Param("browser", description="the browser, if named")],
         risk="read", needs=r"\b(?:search|google|look up|find)",
         triggers=[r"^(?:google|search (?:the web|google|online|the internet) for|look up) (?!.*\bvideos?$)(?P<query>(?:(?!\b(?:and then|then|and (?:play|open|click))\b).)+?)"
                   r"(?: (?:on|in) (?:my |the )?(?P<browser>google|the web|\w+ browser))?$",
                   r"^(?:open|go to) google(?: and| then|,)? (?:search|look up|find)(?: for)? (?P<query>.+)$",
                   r"^(?:search|look up|find) (?P<query>.+?) on (?:google|the web|the internet)$",
                   r"^(?:open|go to) (?:my |the )?(?P<browser>safari|chrome|google chrome|dia|arc|brave|edge|firefox|browser)"
                   r"(?: browser)?(?: and| then|,)? (?:search|google|look up)(?: for)? (?P<query>.+)$"],
         examples=(["google best pizza near me", "search the web for flights to goa", "look up the weather in tokyo",
                    "search google for swift concurrency", "search online for cheap laptops", "google how tall is everest",
                    "look up python decorators", "search the internet for hackathons"], ["find out online when the store opens"])),
    Tool("youtube.search", "find videos or music on YouTube", youtube_search,
         [Param("query", description="what to look for", required=True), Param("browser", description="the browser, if named")],
         risk="read", needs=r"\byoutube\b",
         triggers=[r"^(?:search|find|look up|look for|play|show)(?: me)? (?!(?:the |that |this )?(?:first|second|third|fourth|fifth|"
                   r"1st|2nd|3rd|top|last|next|it|this|that)\b)(?P<query>.+?) (?:on|in) youtube"
                   r"(?: that i have (?:open|opened).*| in (?:my |the )?\w+)?$",
                   r"^(?:search|look up|find|show me)(?: for)? (?:the |a |some )?(?!.*\b(?:and then|then)\b)(?P<query>.+?\bvideos?)$",
                   r"^(?:search|look up) youtube for (?P<query>.+)$",
                   r"^(?:play|find|show|put on|watch)(?: me)? (?:a |an |some |the )?(?:youtube )?(?:video|videos|shorts?|shots) "
                   r"(?:of|for|about|on|by|from) (?P<query>.+?)(?: (?:on|in) youtube)?$",
                   r"^(?:play|find|show|put on|watch)(?: me)? (?:a |an |some )(?P<query>(?!.*\b(?:first|second|third|1st|2nd|3rd|next|last)\b)"
                   r"[\w' -]+? (?:video|videos|shorts)(?: (?:of|by|for|from|about|on) [\w' .,-]+?)?)(?: (?:on|in) youtube)?$"],
         examples=(["find me good music on youtube", "search youtube for lo-fi beats", "play arijit singh on youtube",
                    "find a cooking video on youtube", "look up swift tutorials on youtube", "show me cat videos on youtube",
                    "find music in youtube that I have open in safari", "search youtube for the new trailer"],
                   ["put on some youtube music for me"]), spoken=True),
    Tool("web.github", "open my GitHub repositories, pull requests, issues or notifications", github, risk="read",
         needs=r"\b(?:github|gitub|git hub|repos?|repose|repositories|prs?|pull requests?|issues)\b",
         triggers=[r"^(?:check|open|show|see|go to)(?: me)? (?:my |the )?(?:github |gitub |git hub )?(?:repos?|repose|repositories)(?: on github)?$",
                   r"^(?:open|check) (?:my )?(?:github|gitub|git hub|get up)(?: and| then|,)? (?:check|see|show|open)(?: me)? (?:my |the )?"
                   r"(?:prs?|pull requests?|repos?|repositories|issues|notifications)\b.*$",
                   r"^(?:check|show|open)(?: me)? (?:my |the )?(?:github )?(?:prs?|pull requests?|issues)(?: (?:on|in) github)?(?: that need(?:s)? (?:a )?review(?:ing)?)?$",
                   r"^(?:open|show|check)(?: me)? (?:the )?(?:pull|push) requests? (?:that|which) (?:need|needs) (?:to be )?review(?:ed)?\b.*$"],
         examples=(["check my repos", "open my github and check the PRs", "show my pull requests", "check my repositories",
                    "open the pull requests that need review", "show my github issues", "check my PRs", "open my github repos"],
                   ["anything waiting for my review on github"])),
    Tool("mac.wifi", "turn Wi-Fi on or off", wifi, [Param("on", "boolean", "true for on, false for off")], risk="local",
         needs=r"\b(?:wi-?fi|wireless|internet)",
         triggers=[r"^(?:turn|switch) (?:on|off) (?:the |my )?wi-?fi$", r"^(?:turn|switch) (?:the |my )?wi-?fi (?:on|off)$",
                   r"^wi-?fi (?:on|off)$", r"^(?:disable|enable|disconnect) (?:the |my )?wi-?fi$", r"^is (?:my )?wi-?fi on$"],
         examples=(["turn off my wifi", "turn on wi-fi", "wifi off", "disable wifi", "switch the wifi on", "is my wifi on",
                    "enable wi-fi", "disconnect wifi"], ["kill the internet for a bit"]), spoken=True),
    Tool("mac.hide_all", "hide all apps to show the desktop", hide_all, risk="local",
         needs=r"\b(?:hide|minimi[sz]e|show (?:the |my )?desktop|clear)",
         triggers=[r"^(?:hide|minimi[sz]e) (?:all|every|everything|all the|all my)\b.*$", r"^show (?:me )?(?:the |my )?desktop$",
                   r"^(?:hide|minimi[sz]e) (?:the )?other apps$", r"^clear (?:the |my )?screen$"],
         examples=(["minimise all the apps", "hide everything", "show the desktop", "hide all my windows", "minimize every app",
                    "hide the other apps", "clear my screen", "minimise all the apps I have open"], ["get everything out of my way"])),
]
