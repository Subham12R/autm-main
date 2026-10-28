"""voice/analysis.py: speech or not, loud and clean enough, where it is; and Whisper's own numbers."""

import wave

import numpy as np
import pytest

from autm.voice import analysis

RATE = 16000
rng = np.random.default_rng(0)


def tone(seconds, amp=0.3, hz=220):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * hz * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def silence(seconds, noise=0.0):
    return (noise * rng.standard_normal(int(seconds * RATE))).astype(np.float32)


def talk(amp=0.3, noise=0.0005, lead=0.6):
    return np.concatenate([silence(lead, noise), tone(1.2, amp) + silence(1.2, noise), silence(lead, noise)])


@pytest.mark.parametrize("audio, verdict", [
    (silence(2), "no_speech"),
    (silence(2, 0.002), "no_speech"),                         # a quiet room
    (np.concatenate([silence(1), tone(0.1), silence(1)]), "no_speech"),     # a click
    (talk(), "ok"),
    (talk(amp=0.004, noise=0.0001), "quiet"),
    (np.clip(talk(amp=2.0), -1, 1), "clipped"),
    (talk(amp=0.05, noise=0.04), "noisy"),
])
def test_verdicts(audio, verdict):
    assert analysis.analyze(audio, session=None).verdict == verdict


def test_all_talking_with_no_quiet_part_is_still_speech():
    assert analysis.analyze(tone(2.0), session=None).speech


def test_trim_keeps_the_speech_and_a_little_either_side():
    x = talk(lead=1.0)
    out, r = analysis.prepare(x, session=None)
    a, b = r.span
    assert 0.7 * RATE < a < 1.0 * RATE and 2.2 * RATE < b < 2.5 * RATE
    assert len(out) == b - a and r.vad == "energy"


def test_quiet_speech_is_lifted_but_never_clipped():
    x = talk(amp=0.004, noise=0.0001)
    out, r = analysis.prepare(x, session=None)
    assert analysis.level(out)[0] > r.rms_db + 10 and np.max(np.abs(out)) < 0.9
    loud = talk()
    out, r = analysis.prepare(loud, session=None)
    assert np.max(np.abs(out)) == pytest.approx(np.max(np.abs(loud[r.span[0]:r.span[1]])))


class FakeSilero:
    """Silero's interface: speech probability per window, plus the state it carries."""

    def __init__(self, speech_frames):
        self.speech, self.n, self.shapes = set(speech_frames), 0, []

    def get_inputs(self):
        return [type("I", (), {"name": n})() for n in ("input", "state", "sr")]

    def run(self, _, feed):
        self.shapes.append(feed["input"].shape)
        p = 0.9 if self.n in self.speech else 0.05
        self.n += 1
        return np.array([[p]], np.float32), feed["state"]


def test_silero_reads_each_window_with_its_context():
    s = FakeSilero(range(20, 60))
    r = analysis.analyze(silence(3, 0.001), session=s)
    assert r.vad == "silero" and r.speech and s.shapes[0] == (1, analysis.FRAME + analysis.CONTEXT)
    assert r.speech_s == pytest.approx(40 * analysis.FRAME / RATE)


def test_silero_failing_falls_back_to_the_energy_gate():
    class Broken(FakeSilero):
        def run(self, *_):
            raise RuntimeError("bad model")
    assert analysis.analyze(talk(), session=Broken([])).vad == "energy"


def test_reads_the_apps_wav(tmp_path):
    x = talk()
    p = tmp_path / "u.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    np.testing.assert_allclose(analysis.read(str(p)), x, atol=1e-4)


def test_whisper_confidence():
    segs = [{"text": "book a cab", "avg_logprob": -0.2, "no_speech_prob": 0.1}]
    assert analysis.confident(segs, "book a cab") == pytest.approx(np.exp(-0.2) * 0.9, abs=1e-3)
    assert analysis.confident([], "x") is None
    assert analysis.confident(segs, "thank you. " * 10) == 0.0               # a loop over noise
    assert analysis.compression_ratio("Send the report to Priya by Friday, please.") < 2.4
