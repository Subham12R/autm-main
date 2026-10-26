"""The models on this Mac and the voices you bring: the local writer, Qwen's tool calls, honest failures,
keys never logged."""

import os
import tempfile
from types import SimpleNamespace as NS

import pytest

from autm import guard
from autm.models.local import LocalWriter, parse_tool_calls
from autm.models.providers import Provider
from autm.voice import stt, tts


class FakeQwen:
    """QwenModel's surface: `chat` returns a canned reply and records what it was asked."""
    repo = "mlx-community/Qwen3.5-4B-MLX-4bit"
    loaded = True

    def __init__(self, reply="", fail=False):
        self.reply, self.fail, self.sent = reply, fail, []

    async def chat(self, system, user, images=None, max_tokens=200, tools=None):
        self.sent.append({"system": system, "user": user, "images": images, "tools": tools})
        if self.fail:
            raise RuntimeError("out of memory")
        return self.reply

    def prewarm(self):
        pass

    async def ensure_loaded(self):
        pass


async def test_the_writer_writes_with_its_skill_prompt_and_your_dictionary():
    q = FakeQwen("Sure, on my way!")
    w = LocalWriter(q, terms=["Autm", "Kev"])
    g = await w.generate("compose", "reply that I'm on my way")
    assert g.text == "Sure, on my way!"
    assert "Spell these as written: Autm, Kev" in q.sent[0]["system"] and q.sent[0]["user"] == "reply that I'm on my way"


async def test_tool_declarations_go_to_qwens_template_and_the_call_comes_back():
    q = FakeQwen("<tool_call>\n<function=notes_find>\n<parameter=query>\nrouter password\n</parameter>\n</function>\n</tool_call>")
    decl = [{"type": "function", "function": {"name": "notes_find", "description": "Find notes.",
                                              "parameters": {"type": "object", "properties": {}}}}]
    calls = await LocalWriter(q).tool_calls("where's the router password", decl)
    assert calls == [("notes_find", {"query": "router password"})]
    assert q.sent[0]["tools"] == decl


@pytest.mark.parametrize("reply,want", [
    ('<tool_call>\n<function=timer_start>\n<parameter=seconds>\n300\n</parameter>\n<parameter=label>\npasta\n'
     '</parameter>\n</function>\n</tool_call>', [("timer_start", {"seconds": 300, "label": "pasta"})]),
    ('<tool_call>{"name": "timer_start", "arguments": {"seconds": 300}}</tool_call>', [("timer_start", {"seconds": 300})]),
    ('<think>a timer</think>{"name": "timer_start", "arguments": "{\\"seconds\\": 60}"}', [("timer_start", {"seconds": 60})]),
    ('<tool_call>{"name": "a", "arguments": {"text": "x } y"}}</tool_call><tool_call>{"name": "b", "arguments": {}}</tool_call>',
     [("a", {"text": "x } y"}), ("b", {})]),
    ("I can't do that.", []),
])
def test_qwen_calls_read_in_every_shape(reply, want):
    assert parse_tool_calls(reply) == want


async def test_a_writer_that_fails_raises_instead_of_guessing():
    w = LocalWriter(FakeQwen(fail=True))
    with pytest.raises(RuntimeError):
        await w.generate("chat", "hi")
    with pytest.raises(RuntimeError):
        await w.tool_calls("x", [])
    assert w.failures == 2


async def test_no_writer_says_the_model_isnt_ready():
    from autm.models.writer import NoModel, NoWriter
    with pytest.raises(NoModel, match="isn't ready"):
        await NoWriter().generate("chat", "hi")


def test_keys_never_reach_logs():
    p = Provider.of(NS(kind=NS(value="openai"), base_url=None, api_key="lmstudio-local-key-123", model="m", voice=None))
    assert p.api_key == "lmstudio-local-key-123"
    assert "lmstudio-local-key-123" not in guard.redact("calling with lmstudio-local-key-123")
    assert "[redacted]" in guard.redact("key gsk_abcdefghijklmnopqrstuvwxyz0123")


def test_everything_that_thinks_is_on_this_mac():
    from autm.models.kev import KevDecider
    from autm.server import Backend
    b = Backend(token="t", load_models=False)
    assert isinstance(b.decider, KevDecider) and isinstance(b.writer, LocalWriter) and b.seer.qwen is b.writer.qwen
    b._configure(NS(terms=["Autm"], composio_key=None))
    assert b.writer.terms == ["Autm"]


async def test_transcribe_deletes_the_recording_and_rejects_unknown_engines():
    path = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    with pytest.raises(ValueError):
        await stt.transcribe(path, Provider(kind="nope"), [])
    assert not os.path.exists(path)


def test_voice_lists():
    assert "en_US-lessac-medium" in tts.voices("piper") and "af_heart" in tts.voices("kokoro")
    assert tts.voices("elevenlabs") == []


# MARK: dictation cleanup

class Writes:
    def __init__(self, text):
        self.text, self.asked = text, []

    async def generate(self, skill, user, max_tokens=160):
        from autm.models.writer import Generation
        self.asked.append((skill, user))
        return Generation(self.text, 0, 0, 0)


def test_tidy_removes_fillers_and_stutters():
    from autm.voice.polish import tidy
    assert tidy("um so I I think we should uh ship it") == "So I think we should ship it."
    assert tidy("hmm") == ""
    assert tidy("what time is it?") == "What time is it?"


async def test_polish_uses_the_writer_and_keeps_your_words():
    from autm.voice import polish
    w = Writes("Let's meet at six tomorrow, and bring the slides.")
    out = await polish.polish(w, "um let's meet at five no six tomorrow and uh bring the slides", ["Autm"], "Slack")
    assert out == "Let's meet at six tomorrow, and bring the slides."
    skill, user = w.asked[0]
    assert skill == "dictation" and "<text>" in user and "Autm" in user and "Slack" in user


async def test_polish_rejects_an_answer_instead_of_a_cleanup():
    from autm.voice import polish
    w = Writes("The capital of France is Paris, a city known for the Eiffel Tower.")
    out = await polish.polish(w, "uh what is the capital of france", [], None)
    assert out == "What is the capital of france?"


async def test_short_dictation_skips_the_model():
    from autm.voice import polish
    w = Writes("anything")
    assert await polish.polish(w, "uh yes", [], None) == "Yes." and w.asked == []


def test_voice_models_unload_when_idle():
    from autm.voice.cache import IdleCache
    c = IdleCache(idle_s=0)
    loads = []
    assert c.get("parakeet", lambda: loads.append(1) or "model") == "model"
    assert c.get("parakeet", lambda: loads.append(1) or "other") == "model" and loads == [1]
    assert c.sweep() == ["parakeet"] and "parakeet" not in c


def test_every_engine_is_one_adapter():
    assert {"parakeet", "whisper", "whistle", "openai", "groq", "elevenlabs", "gemini", "deepgram"} <= set(stt.ENGINES)


async def test_a_new_engine_is_one_adapter(monkeypatch):
    @stt.engine("fake")
    async def fake(path, p, terms, language, worker):
        return stt.Heard("turn off the lights", 0.42)
    try:
        path = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
        heard = await stt.transcribe(path, Provider(kind="fake"), [])
        assert heard == stt.Heard("turn off the lights", 0.42) and not os.path.exists(path)
    finally:
        stt.ENGINES.pop("fake", None)


def test_voice_eval_word_error_rate():
    from autm.voice.eval import wer
    assert wer("set the brightness to 40 percent", "Set the brightness to 40%.") == (0, 6)
    assert wer("add buy milk to my to-do list", "add by milk to my to do list") == (1, 8)
    assert wer("open the chat with Meera", "") == (5, 5)


async def test_xai_voice_posts_text_and_saves_mp3(monkeypatch):
    import httpx

    from autm.voice import tts
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["authorization"], json.loads(request.content)
        return httpx.Response(200, content=b"ID3fake")
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    path = await tts.synthesize("Hi", Provider(kind="xai", api_key="xai-key-123", voice="ara"), speed=1.2)
    assert open(path, "rb").read() == b"ID3fake" and path.endswith(".mp3")
    assert seen["url"] == "https://api.x.ai/v1/tts" and seen["auth"] == "Bearer xai-key-123"
    assert seen["body"]["voice_id"] == "ara" and seen["body"]["speed"] == 1.2
    assert tts.voices("xai") == ["eve", "ara", "leo", "rex", "sal"]
