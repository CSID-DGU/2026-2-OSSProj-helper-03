"""공연장 소리 조건 모의 (eval/hall_sim.py): 울림 · 거리 · 객석 소리를 섞는 규칙."""
import numpy as np
import soundfile as sf

from engine.cue_loader import Cue
from eval import hall_sim as hs


def tone(sec=4.0):
    t = np.arange(int(sec * hs.SR)) / hs.SR
    return 0.3 * np.sin(2 * np.pi * 220 * t) * (1 + 0.5 * np.sin(2 * np.pi * 3 * t))


def direct_ratio(dist):
    h = hs.room_response(dist, np.random.default_rng(0))
    return h[0] ** 2 / np.sum(h[1:] ** 2)


def test_farther_mic_hears_less_direct_sound():
    """거리가 멀수록 직접음 / 울림 비가 줄고 (3m 는 1m 보다 9.5dB 낮음), 울림을 섞어도 전체 크기는 그대로."""
    r1, r3, r5 = direct_ratio(1), direct_ratio(3), direct_ratio(5)
    assert r1 > r3 > r5
    assert abs(10 * np.log10(r1 / r3) - 20 * np.log10(3)) < 0.5
    x = tone()
    y = hs.room(x, 3, np.random.default_rng(1))
    assert len(y) == len(x) and abs(hs.rms(y) / hs.rms(x) - 1) < 1e-6


def test_applause_at_song_ends_and_every_40s():
    cues = [Cue(1, 1, "dialogue", "", "a"), Cue(2, 2, "lyric", "", "b"), Cue(3, 3, "lyric", "", "c"),
            Cue(4, 4, "dialogue", "", "d")]
    labels = [(1.0, 1), (5.0, 2), (9.0, 3), (20.0, 4)]
    assert hs.song_ends(cues, labels) == [20.0]
    assert hs.applause_times(100, [20.0], 40) == [20.0, 40.0, 80.0]
    assert hs.applause_times(100, [20.0], 0) == [20.0]


def test_simulate_adds_noise_and_stays_in_range(tmp_path):
    """객석 소리를 섞으면 원래 소리와 달라지고, 넘치지 않으며(±1 안), 같은 seed 면 같은 결과."""
    x = tone(8)
    other = np.random.default_rng(5).standard_normal(hs.SR * 20) * 0.1
    a = hs.simulate(x, np.random.default_rng(7), dist=3, crowd_source=other, applause_at=[3.0])
    b = hs.simulate(x, np.random.default_rng(7), dist=3, crowd_source=other, applause_at=[3.0])
    assert np.array_equal(a, b) and np.max(np.abs(a)) <= 0.98 + 1e-9
    assert np.corrcoef(a, x)[0, 1] < 0.99                     # 울림 · 소음이 섞임
    added = hs.add_crowd(x, other, [3.0], np.random.default_rng(7)) - x
    clap = slice(int(2.0 * hs.SR), int(3.0 * hs.SR))           # 박수는 대사 1초 전부터 (말소리와 같은 크기)
    quiet = slice(int(6.0 * hs.SR), int(7.0 * hs.SR))          # 웅성임만 (18dB 낮게)
    assert hs.rms(added[clap]) > 4 * hs.rms(added[quiet])

    src = tmp_path / "in.wav"
    sf.write(src, x.astype(np.float32), hs.SR, subtype="PCM_16")
    out = tmp_path / "out.wav"
    hs.main(["--audio", str(src), "--out", str(out), "--dist", "5", "--crowd", "--every", "3"])
    y, sr = sf.read(out)
    assert sr == hs.SR and len(y) == len(x)
