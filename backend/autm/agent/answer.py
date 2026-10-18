"""Spoken questions get answered, not acted on: "what's the dollar at in rupees", "who won the match",
"what's this error".

Three sources, picked by the question:
  screen  "this", "here", "on my screen": Autm's eyes (agent/screen.py and the look skill)
  live    about right now (exchange rates, crypto, news, scores): looked up online when
          Settings › Live answers is on (only the question goes out, never the screen)
  gemma   everything else, on this Mac

Exchange rates and crypto prices are said from the numbers themselves; Gemma never states a price
or a rate it didn't just read. Without a lookup it says it can't check instead of guessing.
"""

from __future__ import annotations

import functools
import html
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

log = logging.getLogger("autm.answer")

# MARK: is it a question?

QUESTION = re.compile(
    r"^(?:(?:hey )?autm,?\s+)?(?:(?:so|and|ok(?:ay)?|um+|uh+|hey|please)[,.]?\s+)*"
    r"(?:what(?:'s|s| is| are| was| were| does| do| did)?|how(?:'s| is| are| much| many| do| does| did| long| far| old)?|"
    r"who(?:'s| is| was| won)?|whom|whose|when(?:'s| is| was| did)?|where(?:'s| is| are)?|why(?:'s| is| do| does| did)?|"
    r"which|is|are|was|were|does|do|did|will|would|should|can you tell me|could you tell me|tell me|"
    r"explain|define|convert|compare|any idea|do you know|i wonder)\b", re.I)

# MARK: is it about the screen?

_THIS = re.compile(
    r"\b(?:on (?:my|the) (?:screen|display|desktop)|on screen|i'?m (?:looking at|seeing|watching|reading)|"
    r"(?:this|that|these) (?:error|message|popup|dialog|warning|page|site|website|tab|video|image|picture|photo|"
    r"wallpaper|background|chart|graph|code|function|email|mail|tweet|post|article|doc(?:ument)?|pdf|slide|"
    r"song|person|guy|girl|man|woman|word|sentence|paragraph|table|app|window|screen|icon|button|thing|one)s?|"
    r"(?:in|on) (?:this|here)|(?:what|who)(?:'s| is) (?:this|that)|this here|my wallpaper|my desktop)\b", re.I)
WHOLE_SCREEN = re.compile(r"\b(?:wallpaper|background|desktop|whole screen|entire screen|full screen|both screens)\b", re.I)


def about_screen(task: str) -> bool:
    """A question about what you're looking at: answered by looking, not from memory."""
    from .screen import screen_question
    return screen_question(task) or bool(_THIS.search(task))


# MARK: does it need right now?

_CURRENCIES: dict[str, str] = {
    "dollar": "USD", "dollars": "USD", "usd": "USD", "buck": "USD", "bucks": "USD", "$": "USD",
    "rupee": "INR", "rupees": "INR", "inr": "INR", "rs": "INR", "₹": "INR",
    "euro": "EUR", "euros": "EUR", "eur": "EUR", "€": "EUR",
    "pound": "GBP", "pounds": "GBP", "sterling": "GBP", "gbp": "GBP", "£": "GBP",
    "yen": "JPY", "jpy": "JPY", "yuan": "CNY", "renminbi": "CNY", "cny": "CNY",
    "dirham": "AED", "dirhams": "AED", "aed": "AED", "riyal": "SAR", "riyals": "SAR", "sar": "SAR",
    "franc": "CHF", "francs": "CHF", "chf": "CHF", "ruble": "RUB", "rubles": "RUB", "rouble": "RUB",
    "taka": "BDT", "ringgit": "MYR", "baht": "THB", "dong": "VND", "peso": "MXN", "pesos": "MXN",
    "reais": "BRL", "lira": "TRY", "rand": "ZAR", "naira": "NGN", "shilling": "KES",
}
# words in front of a currency that pick the country ("canadian dollar", "nepali rupee")
_QUALIFIED: dict[str, str] = {
    "canadian dollar": "CAD", "australian dollar": "AUD", "singapore dollar": "SGD", "hong kong dollar": "HKD",
    "new zealand dollar": "NZD", "us dollar": "USD", "american dollar": "USD", "pakistani rupee": "PKR",
    "nepali rupee": "NPR", "nepalese rupee": "NPR", "sri lankan rupee": "LKR", "indian rupee": "INR",
    "japanese yen": "JPY", "chinese yuan": "CNY", "uae dirham": "AED", "saudi riyal": "SAR", "swiss franc": "CHF",
    "british pound": "GBP", "korean won": "KRW", "mexican peso": "MXN", "philippine peso": "PHP",
    "brazilian real": "BRL", "turkish lira": "TRY",
}
_ISO = re.compile(r"\b(USD|INR|EUR|GBP|JPY|CNY|AED|SAR|CHF|CAD|AUD|SGD|HKD|NZD|PKR|NPR|LKR|KRW|MXN|PHP|BRL|TRY|ZAR|"
                  r"RUB|BDT|MYR|THB|VND|NGN|KES)\b")
_FX_WORDS = re.compile(r"\b(?:rate|rates|value|worth|price|convert|conversion|exchange|in|to|against|vs|versus|"
                       r"compared?|comparison|how much|how many|at|today|current|now)\b", re.I)
_CRYPTO: dict[str, str] = {
    "bitcoin": "bitcoin", "btc": "bitcoin", "ethereum": "ethereum", "eth": "ethereum", "ether": "ethereum",
    "solana": "solana", "sol": "solana", "dogecoin": "dogecoin", "doge": "dogecoin", "xrp": "ripple",
    "ripple": "ripple", "cardano": "cardano", "tether": "tether", "usdt": "tether",
    "bnb": "binancecoin", "litecoin": "litecoin", "ltc": "litecoin", "polygon": "matic-network",
}
_CRYPTO_NAMES = {"bitcoin": "Bitcoin", "ethereum": "Ethereum", "solana": "Solana", "dogecoin": "Dogecoin",
                 "ripple": "XRP", "cardano": "Cardano", "tether": "Tether", "binancecoin": "BNB",
                 "litecoin": "Litecoin", "matic-network": "Polygon"}
_NOW = re.compile(
    r"\b(?:current(?:ly)?|right now|today(?:'s)?|tonight|latest|recent(?:ly)?|this (?:week|morning|year|season)|"
    r"yesterday|live|score|scores|who won|winner|result|results|news|headlines|happening|going on|"
    r"stock|stocks|share price|market|sensex|nifty|nasdaq|dow|price of|cost of|how much (?:is|does|are)|"
    r"election|released?|launch(?:ed)?|announced?|weather|temperature)\b", re.I)


_PERSONAL = re.compile(r"\b(?:my|me|i|i'm|i've|mine|our|us|we)\b", re.I)
def personal(text: str) -> bool:
    """About you or this Mac ("my downloads folder", "do I have"): the Mac's own tools answer, not general knowledge."""
    return bool(_PERSONAL.search(text))


_REGION_CURRENCY = {"IN": "INR", "US": "USD", "GB": "GBP", "JP": "JPY", "CN": "CNY", "AE": "AED", "SA": "SAR",
                    "CA": "CAD", "AU": "AUD", "SG": "SGD", "CH": "CHF", "PK": "PKR", "NP": "NPR", "LK": "LKR",
                    "BD": "BDT", "KR": "KRW", "BR": "BRL", "MX": "MXN", "ZA": "ZAR", "NZ": "NZD", "HK": "HKD"}
_EURO = {"DE", "FR", "ES", "IT", "NL", "BE", "AT", "IE", "PT", "FI", "GR", "SK", "SI", "LU", "LT", "LV", "EE", "MT", "CY", "HR"}


@functools.cache
def _mac_locale() -> str:
    try:
        import subprocess
        return subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLocale"], capture_output=True,
                              text=True, timeout=2).stdout.strip()
    except Exception:
        return ""


def home_currency(locale_id: str | None = None) -> str:
    """The Mac's region currency (System Settings › Language & Region), so "the dollar" means "in rupees" in India."""
    if locale_id is None:
        locale_id = _mac_locale()
    m = re.search(r"[_-]([A-Z]{2})\b", locale_id or "")
    region = m.group(1) if m else ""
    return "EUR" if region in _EURO else _REGION_CURRENCY.get(region, "USD")


def _amount(text: str) -> float:
    m = re.search(r"(?<![\w.])(\d+(?:[.,]\d+)*)\s*(?:k\b|thousand|lakh|lakhs|crore|million)?", text, re.I)
    if not m:
        return 1.0
    n = float(m.group(1).replace(",", ""))
    unit = text[m.end(1):m.end()].strip().lower()
    return n * {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "million": 1e6}.get(unit, 1)


def currencies(text: str) -> list[str]:
    """Currencies named in the order they're said ("dollar ... rupee" -> USD, INR)."""
    low = " " + text.lower() + " "
    found: list[tuple[int, str]] = []
    taken: list[range] = []
    for name, code in sorted(_QUALIFIED.items(), key=lambda kv: -len(kv[0])):
        for m in re.finditer(rf"\b{re.escape(name)}s?\b", low):
            found.append((m.start(), code))
            taken.append(range(m.start(), m.end()))
    for m in re.finditer(r"[$₹€£]|\b[a-z]+\b", low):
        if any(m.start() in r for r in taken):
            continue
        if code := _CURRENCIES.get(m.group(0)):
            found.append((m.start(), code))
    for m in _ISO.finditer(text.upper()):
        found.append((m.start() + 1, m.group(1)))
    out: list[str] = []
    for _, code in sorted(found):
        if code not in out:
            out.append(code)
    return out


def crypto(text: str) -> str | None:
    for w in re.findall(r"[a-z]+", text.lower()):
        if w in _CRYPTO:
            return _CRYPTO[w]
    return None


@dataclass
class Need:
    kind: str                       # fx | crypto | web
    base: str | None = None
    quote: str | None = None
    coin: str | None = None
    amount: float = 1.0


def live_need(question: str, home: str = "INR", last_fx: tuple[str, str] | None = None) -> Need | None:
    """What lookup this question needs, or None if it can be answered without one."""
    q = question.strip()
    if coin := crypto(q):
        cs = [c for c in currencies(q) if c != "USD"] or ["USD"]
        return Need("crypto", coin=coin, quote=cs[0], amount=_amount(q))
    cs = currencies(q)
    if cs and (_FX_WORDS.search(q) or len(cs) >= 2):
        if len(cs) >= 2:
            base, quote = cs[0], cs[1]
        elif last_fx and re.match(r"^(?:and |what about |how about |in )", q, re.I):   # "and in euros?"
            base, quote = last_fx[0], cs[0]
        else:
            base = cs[0]
            quote = home if base != home else "USD"
        if base != quote:
            return Need("fx", base=base, quote=quote, amount=_amount(q))
    if _NOW.search(q) and not _PERSONAL.search(q):       # "my meetings today" is a calendar question
        return Need("web")
    return None


# MARK: lookups

Fetch = Callable[[str], Awaitable[Any]]      # url -> parsed JSON (or text for HTML)

TIMEOUT_S = 6.0
FX_URLS = ("https://open.er-api.com/v6/latest/{base}", "https://api.frankfurter.dev/v1/latest?base={base}&symbols={quote}")
CRYPTO_URL = "https://api.coingecko.com/api/v3/simple/price?ids={coin}&vs_currencies={quote}"
SEARCH_URL = "https://html.duckduckgo.com/html/?q={q}"


async def http_json(url: str) -> Any:
    import httpx
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=True,
                                 headers={"User-Agent": "Autm/1.0 (+macOS assistant)"}) as c:
        r = await c.get(url)
        r.raise_for_status()
        return r.json()


async def http_text(url: str) -> str:
    import httpx
    async with httpx.AsyncClient(timeout=TIMEOUT_S, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0)"}) as c:
        r = await c.get(url)
        r.raise_for_status()
        return r.text


def _num(x: float) -> str:
    if x >= 100:
        return f"{x:,.2f}".rstrip("0").rstrip(".") if x < 1e6 else f"{x:,.0f}"
    if x >= 1:
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{x:.4g}"


async def fx(need: Need, get: Fetch = http_json) -> str | None:
    for tmpl in FX_URLS:
        try:
            d = await get(tmpl.format(base=need.base, quote=need.quote))
            rate = float((d.get("rates") or {})[need.quote])
        except Exception as e:
            log.info("fx lookup %s failed: %s", tmpl.split("/")[2], e)
            continue
        if need.amount == 1:
            return f"1 {need.base} is {_num(rate)} {need.quote} right now."
        return f"{_num(need.amount)} {need.base} is {_num(need.amount * rate)} {need.quote} right now, at {_num(rate)} each."
    return None


async def crypto_price(need: Need, get: Fetch = http_json) -> str | None:
    quote = (need.quote or "USD").lower()
    try:
        d = await get(CRYPTO_URL.format(coin=need.coin, quote=quote))
        price = float(d[need.coin][quote])
    except Exception as e:
        log.info("crypto lookup failed: %s", e)
        return None
    name = _CRYPTO_NAMES.get(need.coin or "", need.coin)
    if need.amount == 1:
        return f"{name} is at {_num(price)} {quote.upper()} right now."
    return f"{_num(need.amount)} {name} is {_num(need.amount * price)} {quote.upper()} right now."


_RESULT = re.compile(r'class="result__a"[^>]*>(?P<title>.*?)</a>.*?class="result__snippet"[^>]*>(?P<snip>.*?)</a>', re.S)


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


async def search(question: str, get: Callable[[str], Awaitable[str]] = http_text, k: int = 5) -> list[tuple[str, str]]:
    from urllib.parse import quote_plus
    try:
        page = await get(SEARCH_URL.format(q=quote_plus(question)))
    except Exception as e:
        log.info("web lookup failed: %s", e)
        return []
    return [(_strip(m["title"]), _strip(m["snip"])) for m in _RESULT.finditer(page)][:k]


# MARK: answering

@dataclass
class Turn:
    q: str
    a: str
    at: float


class Answerer:
    """Keeps the last few answered questions so "and in euros?" or "why?" follow on."""

    HISTORY = 4
    FOLLOW_S = 300.0

    def __init__(self, clock=time.monotonic):
        self.turns: list[Turn] = []
        self.last_fx: tuple[str, str] | None = None
        self._clock = clock

    def recent(self) -> list[Turn]:
        now = self._clock()
        return [t for t in self.turns if now - t.at <= self.FOLLOW_S][-self.HISTORY:]

    _FOLLOW = re.compile(r"^(?:and|what about|how about|and what about|so|but|why|really|in)\b.{0,60}$", re.I)

    def follows_on(self, text: str) -> bool:
        """"and in euros?", "what about bitcoin", "why?" right after an answer."""
        return bool(self.recent()) and bool(self._FOLLOW.match(text.strip()))

    def _record(self, q: str, a: str) -> None:
        self.turns = (self.recent() + [Turn(q, a, self._clock())])[-self.HISTORY:]

    def _context(self) -> str:
        lines = [f"You: {t.q}\nAutm: {t.a}" for t in self.recent()]
        return ("Earlier:\n" + "\n".join(lines) + "\n\n") if lines else ""

    async def answer(self, question: str, gemma: Any, *, live: bool, home: str = "INR",
                     get_json: Fetch | None = None, get_text: Callable[[str], Awaitable[str]] | None = None) -> str:
        get_json, get_text = get_json or http_json, get_text or http_text
        need = live_need(question, home, self.last_fx)
        said: str | None = None
        if need is not None and live:
            if need.kind == "fx":
                said = await fx(need, get_json)
                if said:
                    self.last_fx = (need.base or "USD", need.quote or home)
            elif need.kind == "crypto":
                said = await crypto_price(need, get_json)
            else:
                if results := await search(question, get_text):
                    from .. import prompts
                    listing = "\n".join(f"- {t}: {s}" for t, s in results)
                    g = await gemma.generate("live", f"{self._context()}Question: {question}\n\nSearch results:\n"
                                                     f"{prompts.output(listing)}", max_tokens=120)
                    said = _clean(g.text)
            if not said:
                said = "I couldn't check that online right now."
        elif need is not None and need.kind in ("fx", "crypto"):
            said = "Live answers are off, so I can't check today's rate. Turn them on in Settings › Skills."
        if said is None:
            g = await gemma.generate("chat", f"{self._context()}Question: {question}", max_tokens=200)
            said = _clean(g.text) or "I don't have an answer for that"
            if need is not None:                    # needs today's facts, which this Mac doesn't have
                said = f"{said} That might be out of date; I can't check live info right now."
        self._record(question, said)
        return said


def _clean(text: str) -> str:
    from ..models.writer import clean_reply
    return clean_reply(text or "")
