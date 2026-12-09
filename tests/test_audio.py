import numpy as np

from peephole.media.audio import MAX_GAIN, TARGET, louder


def test_quiet_speech_is_lifted_to_near_full_scale():
    t = np.arange(16000) / 16000
    quiet = (np.sin(2 * np.pi * 440 * t) * 2000 + 150).astype(np.int16)  # with DC offset
    out = louder(quiet)
    assert out.dtype == np.int16
    assert abs(float(out.mean())) < 50
    assert 0.8 * TARGET < np.percentile(np.abs(out), 99.9) <= 32767


def test_gain_is_capped_and_silence_stays_silent():
    hiss = np.full(1000, 10, np.int16)
    hiss[::2] = -10
    assert np.abs(louder(hiss)).max() <= 10 * MAX_GAIN + 1
    assert not louder(np.zeros(100, np.int16)).any()
    assert louder(np.zeros(0, np.int16)).size == 0
