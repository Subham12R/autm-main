"""Local dictation: Whisper small for every language, the audio checked first, the style prompt, romanizing."""

from types import SimpleNamespace as NS

import numpy as np
import pytest

from autm.voice import analysis, stt
from autm.voice.roman import romanize


@pytest.mark.parametrize("language, whisper_lang", [
    (None, None), ("auto", None), ("en", "en"), ("de", "de"), ("en-IN", "en"), ("hi", "hi"), ("hinglish", None),
    ("bn", "bn"), ("ta-IN", "ta"),
])
def test_whisper_hears_every_language(language, whisper_lang):
    assert stt.route(language) == whisper_lang


def test_whisper_small_unless_you_pick_another(monkeypatch):
    monkeypatch.delenv("AUTM_WHISPER_MODEL", raising=False)
    assert stt.whisper_repo() == "mlx-community/whisper-small-asr-fp16"
    monkeypatch.setenv("AUTM_WHISPER_MODEL", "mlx-community/whisper-large-v3-turbo-asr-fp16")
    assert stt.whisper_repo().endswith("turbo-asr-fp16")


class FakeWhisper:
    def __init__(self, text, segments=()):
        self.text, self.segments, self.kw, self.audio = text, list(segments), None, None

    def generate(self, audio, **kw):
        self.audio, self.kw = audio, kw
        return NS(text=self.text, segments=self.segments)


def speechy(seconds=1.5, rate=16000, lead=0.5):
    """Silence, then a loud warbling tone (speech-like for the energy gate), then silence."""
    t = np.arange(int(seconds * rate)) / rate
    voice = 0.3 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
    gap = np.zeros(int(lead * rate))
    return np.concatenate([gap, voice, gap]).astype(np.float32)


@pytest.fixture
def heard(monkeypatch):
    """_local_sync with a fake Whisper, on the given audio, no Silero (the energy gate)."""
    def run(text, audio, segments=(), language=None, terms=()):
        w = FakeWhisper(text, segments)
        monkeypatch.setattr(stt, "_load", lambda model=None: w)
        monkeypatch.setattr(analysis, "read", lambda path: audio)
        monkeypatch.setattr(analysis.Silero, "session", classmethod(lambda cls: None))
        return stt._local_sync("x.wav", None, list(terms), language, None), w
    return run


def test_indian_english_gets_its_style_and_your_terms(heard):
    h, w = heard(" Book a cab to Bengaluru ", speechy(),
                 [{"text": "Book a cab", "avg_logprob": -0.1, "no_speech_prob": 0.01}], "en-IN", ["Kustav", "Autm"])
    assert h.text == "Book a cab to Bengaluru" and w.kw["language"] == "en" and h.quality == "ok"
    assert "Bengaluru" in w.kw["initial_prompt"] and w.kw["initial_prompt"].endswith("Kustav, Autm")
    assert 0.85 < h.confidence < 0.92                         # exp(-0.1) * 0.99
    assert len(w.audio) < len(speechy())                      # the silence either side was trimmed


def test_hinglish_stays_in_roman_letters(heard):
    h, w = heard("ठीक है, report भेज दो", speechy(), language="hinglish")
    assert h.text == "Theek hai, report bhej do" and "language" not in w.kw
    assert "theek hai" in w.kw["initial_prompt"]


def test_silence_is_never_transcribed(heard):
    h, w = heard("Thank you for watching!", np.zeros(32000, np.float32))
    assert h.text == "" and h.quality == "no_speech" and w.audio is None


def test_a_pass_that_loops_is_not_trusted(heard):
    loop = "I'm going to go to the store. " * 8
    h, _ = heard(loop, speechy(), [{"text": loop, "avg_logprob": -0.05, "no_speech_prob": 0.0}])
    assert h.confidence == 0.0


@pytest.mark.parametrize("hindi, roman", [("नमस्ते", "Namaste"), ("क्या हाल है", "Kya haal hai"),
                                          ("मैं कल आऊँगा", "Main kal aaoonga"), ("ok, call करो", "ok, call karo"),
                                          ("plain English", "plain English")])
def test_romanize(hindi, roman):
    assert romanize(hindi) == roman
