"""Local dictation: Parakeet or Whisper by language, Indian English and Hinglish prompts, romanizing."""

from types import SimpleNamespace as NS

import pytest

from autm.voice import stt
from autm.voice.roman import romanize


@pytest.mark.parametrize("language, engine, whisper_lang", [
    (None, "parakeet", None), ("auto", "parakeet", None), ("en", "parakeet", None), ("de", "parakeet", None),
    ("en-IN", "whisper", "en"), ("hi", "whisper", "hi"), ("hinglish", "whisper", None), ("bn", "whisper", "bn"),
    ("ta-IN", "whisper", "ta"),
])
def test_route_picks_the_engine_for_the_language(language, engine, whisper_lang):
    assert stt.route(language) == (engine, whisper_lang)


class FakeWhisper:
    def __init__(self, text, segments=()):
        self.text, self.segments, self.kw = text, list(segments), None

    def generate(self, path, **kw):
        self.kw = kw
        return NS(text=self.text, segments=self.segments)


def test_indian_english_goes_to_whisper_with_its_style_and_your_terms(monkeypatch):
    w = FakeWhisper(" Book a cab to Bengaluru ", [{"text": "Book a cab", "avg_logprob": -0.1, "no_speech_prob": 0.01}])
    monkeypatch.setattr(stt, "_local", lambda kind, model: w if kind == "whisper" else None)
    h = stt._local_sync("x.wav", "local", None, ["Kustav", "Autm"], "en-IN")
    assert h.text == "Book a cab to Bengaluru" and w.kw["language"] == "en"
    assert "Bengaluru" in w.kw["initial_prompt"] and w.kw["initial_prompt"].endswith("Kustav, Autm")
    assert 0.85 < h.confidence < 0.92                         # exp(-0.1) * 0.99


def test_hinglish_stays_in_roman_letters(monkeypatch):
    w = FakeWhisper("ठीक है, report भेज दो")
    monkeypatch.setattr(stt, "_local", lambda kind, model: w)
    h = stt._local_sync("x.wav", "local", None, [], "hinglish")
    assert h.text == "Theek hai, report bhej do" and "language" not in w.kw
    assert "theek hai" in w.kw["initial_prompt"]


def test_english_goes_to_parakeet_without_whisper_options(monkeypatch):
    p = FakeWhisper("open spotify")
    monkeypatch.setattr(stt, "_local", lambda kind, model: p if kind == "parakeet" else None)
    h = stt._local_sync("x.wav", "local", None, ["Autm"], None)
    assert h.text == "open spotify" and p.kw == {} and h.confidence is None


@pytest.mark.parametrize("hindi, roman", [("नमस्ते", "Namaste"), ("क्या हाल है", "Kya haal hai"),
                                          ("मैं कल आऊँगा", "Main kal aaoonga"), ("ok, call करो", "ok, call karo"),
                                          ("plain English", "plain English")])
def test_romanize(hindi, roman):
    assert romanize(hindi) == roman
