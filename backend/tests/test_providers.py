"""Bring-your-own models and voices: provider clients, honest failures (no local model), keys never logged."""

import json
import os
import tempfile
from types import SimpleNamespace as NS

import pytest

from autm import guard
from autm.models.providers import Provider, RemoteWriter, _Client
from autm.voice import stt, tts


def openai_reply(text=None, calls=()):
    tool_calls = [NS(function=NS(name=n, arguments=json.dumps(a))) for n, a in calls]
    return NS(choices=[NS(message=NS(content=text, tool_calls=tool_calls or None))])


class FakeOpenAI:
    def __init__(self, reply=None, fail=False):
        self.reply, self.fail, self.sent = reply, fail, []
        self.chat = NS(completions=NS(create=self._create))

    async def _create(self, **kw):
        self.sent.append(kw)
        if self.fail:
            raise ConnectionError("connection refused")
        return self.reply


def writer(client_openai) -> RemoteWriter:
    w = RemoteWriter(Provider(kind="openai", base_url="http://localhost:11434/v1", model="llama3.2"), terms=["Autm", "Clef"])
    w.client.openai = client_openai
    return w


async def test_openai_compatible_writes_with_gemmas_system_prompt():
    fake = FakeOpenAI(openai_reply("Sure, on my way!"))
    w = writer(fake)
    g = await w.generate("compose", "reply that I'm on my way")
    assert g.text == "Sure, on my way!"
    sent = fake.sent[0]
    assert sent["model"] == "llama3.2" and sent["messages"][0]["role"] == "system"
    assert "Spell these as written: Autm, Clef" in sent["messages"][0]["content"]


async def test_openai_tool_calls_parse():
    fake = FakeOpenAI(openai_reply(calls=[("notes_find", {"query": "router password"})]))
    w = writer(fake)
    calls = await w.tool_calls("where's the router password", [{"type": "function", "function": {
        "name": "notes_find", "description": "Find notes.", "parameters": {"type": "object", "properties": {}}}}])
    assert calls == [("notes_find", {"query": "router password"})]
    assert fake.sent[0]["tools"][0]["function"]["name"] == "notes_find"


async def test_provider_down_raises_instead_of_running_a_local_model():
    w = writer(FakeOpenAI(fail=True))
    with pytest.raises(ConnectionError):
        await w.generate("chat", "hi")
    with pytest.raises(ConnectionError):
        await w.tool_calls("x", [])
    assert w.failures == 2


async def test_no_writer_says_to_pick_a_model():
    from autm.models.writer import NoModel, NoWriter
    with pytest.raises(NoModel, match="Pick a model"):
        await NoWriter().generate("chat", "hi")


async def test_anthropic_tool_use_blocks():
    c = _Client.__new__(_Client)
    c.p = Provider(kind="anthropic", model="claude-opus-5-5")

    async def create(**kw):
        c.sent = kw
        return NS(content=[NS(type="text", text="ok"), NS(type="tool_use", name="timer_start", input={"seconds": 300})])
    c.anthropic = NS(messages=NS(create=create))
    decl = [{"type": "function", "function": {"name": "timer_start", "description": "Start a timer.",
                                              "parameters": {"type": "object", "properties": {"seconds": {"type": "integer"}}}}}]
    assert await c.tools("system", "five minute timer", decl, 256) == [("timer_start", {"seconds": 300})]
    assert c.sent["tools"][0]["input_schema"]["properties"]["seconds"]["type"] == "integer"


def test_keys_never_reach_logs():
    p = Provider.of(NS(kind=NS(value="openai"), base_url=None, api_key="lmstudio-local-key-123", model="m", voice=None))
    assert p.api_key == "lmstudio-local-key-123"
    assert "lmstudio-local-key-123" not in guard.redact("calling with lmstudio-local-key-123")
    assert "[redacted]" in guard.redact("key gsk_abcdefghijklmnopqrstuvwxyz0123")


def test_server_switches_models_on_config():
    from autm.server import Backend
    b = Backend(token="t", load_models=False)
    cfg = NS(writer=NS(kind=NS(value="openai"), base_url="http://localhost:1234/v1", api_key=None, model="qwen", voice=None),
             eyes=NS(kind=NS(value="local"), base_url=None, api_key=None, model=None, voice=None), terms=["Autm"])
    b._configure(cfg)
    assert isinstance(b.writer, RemoteWriter) and b.seer is None and b.decider.ready.is_set()
    cfg.writer = NS(kind=NS(value="local"), base_url=None, api_key=None, model=None, voice=None)
    b._configure(cfg)
    from autm.models.writer import NoWriter
    assert isinstance(b.writer, NoWriter) and not b.decider.ready.is_set()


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
