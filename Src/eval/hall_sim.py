"""공연장 소리 조건 모의 (#49, 12/8). 녹음에 울림 · 거리 · 객석 소리를 섞어 노트북 마이크로 받은 것처럼 만든다.

스피커로 틀고 노트북 마이크로 다시 받는 실제 거리 시험 전에, 위치 추적이 어느 정도 버티는지 보려는 것.
가짜 방 응답과 합성 박수라 실제 공연장과는 다를 수 있다. 만든 녹음은 eval.run_eval 로 인식해 eval.suite 로 채점한다.

  python -m eval.hall_sim --audio <녹음.wav> --out <결과.wav> [--dist 3] [--crowd --babble <다른 녹음.wav>]
                          [--cues <큐.csv> --labels <라벨.txt>]

- 울림 (--dist, 소리가 벽 · 천장에 부딪혀 남아 울리는 것): 지수로 줄어드는 잡음을 방 응답으로 씀 (RT60 1.0초 = 소극장). 직접음과 울림 비(DRR)를 1m 에서 +4dB 로 두고
  거리만큼 직접음을 줄임 (3m -5.5dB, 5m -10dB). 노트북 마이크 자동 음량처럼 전체 크기는 원래 녹음에 맞춤
- 방 잡음: 분홍 잡음 (냉난방 같은 바닥 소리). 말소리보다 울림 없으면 25dB, 3m 는 20dB, 5m 는 15dB 낮게 (--noise-db 로 바꿈)
- 객석 (--crowd): 다른 녹음(--babble)을 거꾸로 돌린 4갈래를 섞어 높은 소리를 깎은 웅성임(말소리보다 18dB 낮게)과,
  30명이 초당 4번쯤 치는 박수 3초 (말소리와 같은 크기, 끝으로 갈수록 줄어듦). 박수는 노래가 끝나고 대사가 시작하기
  1초 전(--cues, --labels 가 있으면)과 40초마다
- 같은 --seed 면 같은 결과
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 16000


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x))) + 1e-12)


def fft_conv(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """x * h (앞 len(x) 만)"""
    n = len(x) + len(h) - 1
    m = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(h, m), m)[: len(x)]


def room_response(dist: float, rng: np.random.Generator, rt60: float = 1.0, drr_1m: float = 4.0) -> np.ndarray:
    """가짜 방 응답: 첫 샘플이 직접음, 5ms 뒤부터 지수로 줄어드는 울림 (에너지 1). DRR = drr_1m - 20log10(dist)"""
    t = np.arange(int(rt60 * 1.2 * SR)) / SR
    tail = rng.standard_normal(len(t)) * np.exp(-6.91 * t / rt60)
    tail[: int(0.005 * SR)] = 0
    tail /= np.sqrt(np.sum(np.square(tail)))
    h = tail.copy()
    h[0] += 10 ** ((drr_1m - 20 * np.log10(dist)) / 20)
    return h


def room(x: np.ndarray, dist: float, rng: np.random.Generator, rt60: float = 1.0) -> np.ndarray:
    y = fft_conv(x, room_response(dist, rng, rt60))
    return y * rms(x) / rms(y)


def pink(n: int, rng: np.random.Generator) -> np.ndarray:
    f = np.fft.rfft(rng.standard_normal(n))
    k = np.arange(len(f), dtype=float)
    k[0] = 1
    return np.fft.irfft(f / np.sqrt(k), n)


def smooth(x: np.ndarray, taps: int) -> np.ndarray:
    return np.convolve(x, np.ones(taps) / taps, mode="same")


def babble(source: np.ndarray, n: int, rng: np.random.Generator, voices: int = 4) -> np.ndarray:
    """다른 녹음의 아무 곳을 거꾸로 돌려 voices 갈래 섞음 (알아들을 수 없는 웅성임)"""
    if len(source) <= n:
        source = np.tile(source, n // max(1, len(source)) + 2)
    out = np.zeros(n)
    for _ in range(voices):
        s = int(rng.integers(0, len(source) - n))
        out += source[s:s + n][::-1]
    return smooth(out, 15)


def applause(rng: np.random.Generator, sec: float = 3.0, people: int = 30, rate: float = 4.0) -> np.ndarray:
    n = int(sec * SR)
    y = np.zeros(n)
    m = int(0.012 * SR)
    clap = rng.standard_normal(m) * np.exp(-np.arange(m) / (0.003 * SR))
    for _ in range(people):
        t = rng.uniform(0, 0.3)
        while t < sec:
            i = int(t * SR)
            seg = clap[: max(0, min(m, n - i))]
            y[i:i + len(seg)] += seg * rng.uniform(0.5, 1.0)
            t += rng.exponential(1 / rate)
    y *= np.linspace(1, 0.15, n)
    return y - smooth(y, 5)            # 낮은 소리를 조금 깎아 손뼉 소리처럼


def song_ends(cues, labels: list[tuple[float, int]]) -> list[float]:
    """가사 줄 다음에 가사가 아닌 줄이 시작하는 시각 (노래가 끝나고 박수가 나올 자리)"""
    kind = {c.id: c.type for c in cues}
    return [t for (_, a), (t, b) in zip(labels, labels[1:]) if kind.get(a) == "lyric" and kind.get(b) != "lyric"]


def applause_times(duration: float, ends: list[float], every: float = 40.0) -> list[float]:
    grid = list(np.arange(every, duration - 5, every)) if every > 0 else []
    return sorted({round(float(t), 1) for t in [*ends, *grid]})


def add_crowd(x: np.ndarray, source: np.ndarray, at: list[float], rng: np.random.Generator,
              murmur_db: float = 18.0) -> np.ndarray:
    speech = rms(x)
    b = babble(source, len(x), rng)
    y = x + b * speech / 10 ** (murmur_db / 20) / rms(b)
    for t in at:
        a = applause(rng)
        i = max(0, int((t - 1.0) * SR))
        a = a[: max(0, len(x) - i)]
        y[i:i + len(a)] += a * speech / rms(a)
    return y


def simulate(x: np.ndarray, rng: np.random.Generator, dist: float | None = None, crowd_source: np.ndarray | None = None,
             applause_at: list[float] | None = None, noise_db: float | None = None) -> np.ndarray:
    """울림(dist 가 있으면) → 객석(crowd_source 가 있으면) → 방 잡음 → 넘치지 않게 크기 맞춤"""
    y = room(x, dist, rng) if dist else x.copy()
    if crowd_source is not None:
        y = add_crowd(y, crowd_source, applause_at or [], rng)
    if noise_db is None:
        noise_db = 25.0 if not dist else 15.0 if dist >= 5 else 20.0
    p = pink(len(x), rng)
    y = y + p * rms(x) / 10 ** (noise_db / 20) / rms(p)
    return y / max(1.0, float(np.max(np.abs(y))) / 0.98)


def main(argv=None):
    ap = argparse.ArgumentParser(description="공연장 소리 조건 모의 (울림 · 거리 · 객석)")
    ap.add_argument("--audio", required=True, help="원래 녹음 (16kHz 모노 wav)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--dist", type=float, help="마이크까지 거리(m). 없으면 울림 없음")
    ap.add_argument("--crowd", action="store_true", help="객석 웅성임과 박수")
    ap.add_argument("--babble", help="웅성임을 만들 다른 녹음 (--crowd 일 때. 없으면 원래 녹음)")
    ap.add_argument("--cues", help="큐 파일 (박수를 노래 끝에 넣을 때)")
    ap.add_argument("--labels", help="정답 라벨 (박수를 노래 끝에 넣을 때)")
    ap.add_argument("--every", type=float, default=40.0, help="박수 간격(초), 0 이면 노래 끝에만")
    ap.add_argument("--noise-db", type=float, help="방 잡음을 말소리보다 이만큼 낮게 (기본: 울림 없으면 25, 5m 이상 15, 아니면 20)")
    ap.add_argument("--seed", type=int, default=1208)
    a = ap.parse_args(argv)

    x, sr = sf.read(a.audio, dtype="float64")
    if sr != SR or x.ndim != 1:
        sys.exit(f"16kHz 모노 wav 만 받습니다 ({sr}Hz, {x.ndim}채널)")
    rng = np.random.default_rng(a.seed)
    source, at = None, []
    if a.crowd:
        source = sf.read(a.babble, dtype="float64")[0] if a.babble else x
        ends = []
        if a.cues and a.labels:
            from engine.cue_loader import load_cues
            from eval.metrics import read_labels
            ends = song_ends(load_cues(a.cues), read_labels(a.labels))
        at = applause_times(len(x) / SR, ends, a.every)
    y = simulate(x, rng, a.dist, source, at, a.noise_db)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    sf.write(a.out, y.astype(np.float32), SR, subtype="PCM_16")
    print(f"{a.out}  {len(y) / SR:.1f}초  거리 {a.dist or '-'}m  박수 {len(at)}곳")


if __name__ == "__main__":
    main()
