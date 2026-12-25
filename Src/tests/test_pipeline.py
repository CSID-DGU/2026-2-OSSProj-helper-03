"""가짜 음성인식 + 30배속 재생으로 파이프라인 전체를 돌려 본다 (소리 · API 없이)."""
import threading
import time

import numpy as np
import pytest
from conftest import FakeSTT

from engine.pipeline import Pipeline, implausible
from engine.stt import make_engine
from engine.stt.base import STTEngine


def run(cues, audio, texts, **kw):
    msgs = []
    stt = FakeSTT(texts)
    pipe = Pipeline(cues, audio, stt, msgs.append, speed=30, **kw)
    pipe.start()
    pipe.source.done.wait(timeout=10)     # 녹음 끝까지
    time.sleep(0.3)                        # 마지막 인식 처리
    pipe.stop()
    pipe.join(timeout=5)
    return msgs, stt


def test_status_continues_after_audio_ends(sample_cues):
    msgs = []
    pipe = Pipeline(sample_cues, np.zeros(16000 * 3, dtype="float32"), FakeSTT([]), msgs.append, speed=30)
    pipe.start()
    pipe.source.done.wait(timeout=5)
    time.sleep(2.2)                        # 녹음이 끝난 뒤에도 1초마다 상태가 와야 화면이 '응답 없음'을 띄우지 않음
    pipe.stop()
    pipe.join(timeout=5)
    after = [m for m in msgs if m["type"] == "input.status" and m["audio_level"] == 0]
    assert len(after) >= 2


def of(msgs, kind):
    return [m for m in msgs if m["type"] == kind]


def test_follows_and_sends_status(sample_cues, silence):
    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs, stt = run(sample_cues, silence, [c.text for c in lines[:5]])
    pos = of(msgs, "position.update")
    assert [m["cue_id"] for m in pos] == [c.id for c in lines[:5]]
    assert all(0 <= m["confidence"] <= 1 for m in pos)
    assert of(msgs, "input.status")                       # 상태 메시지가 간다
    assert stt.hints_seen[0] and stt.hints_seen[0][0]     # 대본 힌트가 엔진에 들어간다


def test_deviation_start_and_return(sample_cues, silence):
    lines = [c for c in sample_cues if c.type == "dialogue"]
    off = ["아 오늘 비 진짜 많이 오네 여러분", "근데 이 차 너무 뜨거운데 정말로", "잠깐만 내가 무슨 말 하려고 했지"]
    texts = [lines[0].text, lines[1].text] + off + [lines[4].text]
    msgs, _ = run(sample_cues, silence, texts, deviate_after=0.1)
    every = of(msgs, "deviation.alert")
    alerts = [a for a in every if not a.get("soft")]
    assert len(alerts) == 2
    assert alerts[0]["return_cue_id"] is None
    assert alerts[1]["return_cue_id"] == lines[4].id and alerts[1]["since"] == alerts[0]["since"]
    assert alerts[1]["deviation_type"] == "skip"           # 2번째 줄 → 5번째 줄 = 건너뜀
    # 대본에 없는 긴 말은 안 맞는 결과 한 번에 먼저 약한 알림 (extra_jamo), 같은 since 로 이탈 알림이 덮어씀
    assert every[0].get("soft") and every[0]["since"] == alerts[0]["since"] and len(every) == 3


def test_implausible_filter():
    assert implausible("가" * 44, "", 3)                   # 3초에 44음절 (지어낸 결과)
    assert not implausible("가" * 30, "", 3)               # 두 사람이 겹쳐 말하면 3초에 30음절도 나옴
    assert not implausible("가" * 30, "", 2.5)             # 빠른 설정(2.5초 조각)에서 겹쳐 말한 곳은 2.5초에 29~30음절
    assert implausible("가" * 38, "", 2.5)
    assert implausible("우산 챙겨", "우산 챙겨", 3)              # 직전과 똑같음
    assert implausible("아 아 아 아", "", 3)                 # 같은 말 반복
    assert not implausible("빛이 다시 돌아올 거예요", "", 3)


def test_overlapping_chunks(sample_cues, silence):
    """3초 조각을 1.5초마다 보내면 인식 횟수가 두 배 가까이 되고, 조각 길이는 3초를 유지한다."""
    seen = []

    class Recorder(FakeSTT):
        def transcribe(self, audio, hints=None):
            seen.append(len(audio))
            return super().transcribe(audio, hints)

    msgs = []
    pipe = Pipeline(sample_cues, silence[:16000 * 12], Recorder([]), msgs.append, speed=30,
                    chunk_sec=3.0, hop_sec=1.5)
    pipe.start()
    pipe.source.done.wait(timeout=5)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    assert len(seen) >= 7                                  # 12초 / 1.5초 = 8번 (3초 미만 첫 조각 포함)
    assert max(seen) == 16000 * 3                          # 조각 길이는 3초


# ── 동시 인식 요청 (느린 엔진) ───────────────────────────────
def clock_audio(sec: float) -> np.ndarray:
    """샘플 값 = 시각(초) / 100 인 가짜 소리. 가짜 음성인식이 조각 끝 시각을 알 수 있게."""
    return (np.arange(int(sec * 16000)) / 16000 / 100).astype("float32")


class SlowSTT(STTEngine):
    """조각 끝 시각마다 정해 둔 글자를 정해 둔 시간 뒤에 돌려준다 (동시에 여러 번 불려도 됨)."""
    key = label = "slow"
    mode = "chunk"

    def __init__(self, texts: dict[float, str], delay):
        self.texts, self.delay = texts, delay
        self.active = self.peak = 0
        self.lock = threading.Lock()

    def transcribe(self, audio, hints=None):
        end = round(float(audio[-1]) * 100 * 2) / 2     # 0.5초 단위
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(self.delay(end))
        with self.lock:
            self.active -= 1
        return self.texts.get(end, "")


def run_slow(cues, stt, workers, sec=9.0):
    """10배속, 3초 조각을 1.5초마다. 인식 스레드가 남은 결과까지 처리하고 끝날 때까지 기다린다."""
    msgs = []
    pipe = Pipeline(cues, clock_audio(sec), stt, msgs.append, speed=10, chunk_sec=3.0, hop_sec=1.5,
                    stt_workers=workers)
    pipe.start()
    for th in pipe.threads:
        if th.name.endswith("_chunk_loop"):
            th.join(timeout=5)
    pipe.stop()
    pipe.join(timeout=5)
    return pipe, [m["transcript"] for m in of(msgs, "position.update")]


def test_concurrent_requests_keep_up_in_order(sample_cues):
    """인식이 간격보다 느려도(2.5초 > 1.5초) 동시에 보내면 조각을 건너뛰지 않고, 결과는 조각 순서대로."""
    lines = [c.text for c in sample_cues if c.type == "dialogue"]
    ends = [1.5 * (i + 1) for i in range(6)]            # 9초 녹음 → 조각 끝 1.5, 3, ..., 9초
    texts = dict(zip(ends, lines))

    pipe, shown = run_slow(sample_cues, SlowSTT(texts, lambda end: 0.25), workers=1)
    assert pipe.stats["skipped"] > 0 and len(pipe.records) < len(ends)    # 하나씩이면 밀려서 건너뜀
    assert shown == sorted(shown, key=lines.index)

    stt = SlowSTT(texts, lambda end: 0.25)
    pipe, shown = run_slow(sample_cues, stt, workers=3)
    assert stt.peak >= 2                                                   # 실제로 동시에 보냄
    assert [r["chunk_end"] for r in pipe.records] == ends
    assert pipe.stats == {"skipped": 0, "late": 0, "late_dropped": 0, "paused": 0}
    assert shown == lines[:6]                                              # 처리는 조각 순서대로


def test_late_result_is_used_when_it_arrives(sample_cues, monkeypatch):
    """앞 조각이 느려 뒤 조각이 먼저 끝나면 기다리지 않고 뒤 조각부터 쓰고, 앞 조각은 도착하면 쓴다."""
    import engine.pipeline as P
    monkeypatch.setattr(P, "LATE_KEEP_SEC", 100.0)   # 언제 와도 쓰게 (CI 가 느려도 결과가 같게)
    lines = [c.text for c in sample_cues if c.type == "dialogue"]
    ends = [1.5 * (i + 1) for i in range(6)]
    texts = dict(zip(ends, lines))
    pipe, shown = run_slow(sample_cues, SlowSTT(texts, lambda end: 0.6 if end == 3.0 else 0.05), workers=3)
    assert pipe.stats["late"] == 1 and pipe.stats["late_dropped"] == 0
    rec = next(r for r in pipe.records if r["chunk_end"] == 3.0)
    assert rec["late"] and rec["late_used"]
    assert shown.index(texts[4.5]) < shown.index(texts[3.0])             # 화면은 느린 요청을 기다리지 않음


def test_too_old_late_result_is_dropped(sample_cues, monkeypatch):
    """한참 늦게 온 결과(가장 최근 조각보다 LATE_KEEP_SEC 넘게 앞선 소리)는 버린다."""
    import engine.pipeline as P
    monkeypatch.setattr(P, "LATE_KEEP_SEC", 0.5)     # 뒤 조각(4.5초)보다 1.5초 앞선 소리 → 반드시 버림
    lines = [c.text for c in sample_cues if c.type == "dialogue"]
    ends = [1.5 * (i + 1) for i in range(6)]
    texts = dict(zip(ends, lines))
    pipe, shown = run_slow(sample_cues, SlowSTT(texts, lambda end: 0.6 if end == 3.0 else 0.05), workers=3)
    assert pipe.stats["late"] == 1 and pipe.stats["late_dropped"] == 1
    assert shown == [texts[e] for e in ends if e != 3.0]


def test_workers_default_and_env(sample_cues, silence, monkeypatch):
    """동시 요청 수: Pipeline 인자 > HELPER_STT_WORKERS > 엔진 기본값 (로컬 whisper 1)."""
    monkeypatch.delenv("HELPER_STT_WORKERS", raising=False)
    assert make_engine("whisper").workers == 1
    assert make_engine("google").workers > 1
    monkeypatch.setenv("HELPER_STT_WORKERS", "2")
    assert make_engine("whisper").workers == 2
    assert Pipeline(sample_cues, silence, FakeSTT([]), print).workers == 1
    assert Pipeline(sample_cues, silence, FakeSTT([]), print, stt_workers=4).workers == 4


def test_aligner_settings_and_sound_clock(sample_cues, silence):
    """HELPER_ALIGN 설정이 추적기에 들어가고, 추적기 시계가 조각의 소리 끝 시각을 따라간다."""
    from engine.aligner import parse_settings
    lines = [c for c in sample_cues if c.type == "dialogue"]
    pipe = Pipeline(sample_cues, silence, FakeSTT([c.text for c in lines[:3]]), lambda m: None, speed=30,
                    aligner_kw=parse_settings("ahead=7, pace=0"))
    assert pipe.aligner.ahead == 7 and pipe.aligner.pace == 0
    pipe.start()
    pipe.source.done.wait(timeout=10)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    assert pipe.aligner.clock == max(r["chunk_end"] for r in pipe.records)


def test_typed_input_follows_script_and_flags_adlib(sample_cues):
    """대사 입력 테스트: 친 글자를 인식 결과로 보고 실제 추적기 · 이탈 감지로 따라간다 (소리 · 음성인식 없이)."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append, deviate_after=0.2)
    pipe.start()
    for c in lines[:3]:
        pipe.say(c.text)
    assert [m["cue_id"] for m in of(msgs, "position.update")] == [c.id for c in lines[:3]]
    pipe.say("아 오늘 비 진짜 많이 오네 여러분 우산 챙기셨어요")       # 대본에 없는 말 두 번
    time.sleep(0.3)
    pipe.say("버스 정류장까지 뛰어오느라 숨이 다 차네요 정말로")
    alerts = of(msgs, "deviation.alert")
    assert alerts and alerts[0]["deviation_type"] == "adlib" and alerts[0]["return_cue_id"] is None
    pipe.say(lines[3].text)                                          # 대본으로 돌아옴 → 복귀 알림
    assert of(msgs, "deviation.alert")[-1]["return_cue_id"] == lines[3].id
    time.sleep(1.2)
    assert of(msgs, "input.status")[-1]["audio_level"] > 0           # 0 이면 화면이 '입력 없음'
    pipe.stop()
    pipe.join(timeout=3)


def test_position_update_carries_passed_lines(sample_cues):
    """줄을 건너뛰고 앞으로 가면 위치 갱신에 그 사이 들은 줄(passed_ids)이 붙는다 (화면이 송출 칸에 지나간 줄로 보여 줌)."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append)
    pipe.start()
    pipe.say(lines[0].text)
    pipe.say(lines[1].text + " " + lines[2].text)
    ups = of(msgs, "position.update")
    assert "passed_ids" not in ups[0]
    assert ups[-1]["cue_id"] == lines[2].id and ups[-1]["passed_ids"] == [lines[1].id]
    pipe.stop()
    pipe.join(timeout=3)


def test_say_only_in_typed_input_session(sample_cues, silence):
    import pytest
    pipe = Pipeline(sample_cues, silence, FakeSTT([]), print)
    with pytest.raises(ValueError):
        pipe.say("안녕하세요")


def test_operator_jump_moves_position_and_closes_deviation(sample_cues):
    """위치 맞추기: 추적 위치를 옮기고, 이탈 중이었으면 그 큐를 복귀로 알린다 (화면 알림 카드가 닫히게)."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append, deviate_after=0.2)
    pipe.say(lines[0].text)
    pipe.say("아 오늘 비 진짜 많이 오네 여러분 우산 챙기셨어요")
    time.sleep(0.3)
    pipe.say("버스 정류장까지 뛰어오느라 숨이 다 차네요 정말로")
    assert of(msgs, "deviation.alert")[-1]["return_cue_id"] is None          # 이탈 중
    assert pipe.jump_to(lines[5].id)
    assert of(msgs, "position.update")[-1] == {"type": "position.update", "cue_id": lines[5].id,
                                                "confidence": 1.0, "latency_ms": 0, "transcript": ""}
    assert of(msgs, "deviation.alert")[-1]["return_cue_id"] == lines[5].id    # 맞춘 곳으로 복귀
    assert not pipe.detector.deviating
    assert not pipe.jump_to(99999)                                             # 모르는 큐


def test_file_playback_reports_audio_position(sample_cues):
    """녹음 재생 회차는 input.status 에 재생 위치(audio_sec)를 담는다 (화면이 같은 녹음을 맞춰 틀 때)."""
    msgs = []
    pipe = Pipeline(sample_cues, np.zeros(16000 * 30, dtype="float32"), FakeSTT([]), msgs.append, speed=10)
    pipe.start()
    deadline = time.time() + 2.5                       # 1초마다 오는 상태 메시지를 두 번 받을 때까지 (CI 가 느려도)
    while time.time() < deadline and len([m for m in of(msgs, "input.status") if "audio_sec" in m]) < 2:
        time.sleep(0.05)
    pipe.stop()
    pipe.join(timeout=3)
    sec = [m["audio_sec"] for m in of(msgs, "input.status") if "audio_sec" in m]
    assert len(sec) >= 2 and 0 <= sec[0] < sec[-1] <= 30


def test_repeated_recognition_failures_are_reported_once(sample_cues, silence):
    """음성인식이 연달아 실패하면(인터넷 끊김 · 키 만료) 화면에 한 번 알린다. 성공하면 다시 센다."""
    from engine.pipeline import FAIL_ALERT_AFTER

    class Flaky(STTEngine):
        key = label = "flaky"
        mode = "chunk"

        def __init__(self):
            self.calls = 0

        def transcribe(self, audio, hints=None):
            self.calls += 1
            if self.calls <= 5 or self.calls == 7:       # 다섯 번 실패, 한 번 성공, 다시 한 번 실패
                raise ConnectionError("network down")
            return ""

    msgs = []
    pipe = Pipeline(sample_cues, silence, Flaky(), msgs.append, speed=30)
    pipe.start()
    pipe.source.done.wait(timeout=10)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    errors = of(msgs, "engine.error")
    assert len(errors) == 1 and errors[0]["during"] == "recognize"
    assert f"{FAIL_ALERT_AFTER}번" in errors[0]["message"] and "network down" in errors[0]["message"]


def test_is_loud():
    """빈 인식 결과가 인식 끊김(소리 큼)인지 배우가 쉰 것(조용함)인지 가르는 소리 크기."""
    import numpy as np

    from engine.pipeline import is_loud

    t = np.arange(16000) / 16000
    assert is_loud((0.3 * np.sin(2 * np.pi * 220 * t)).astype("float32"))       # 약 -13dBFS
    assert not is_loud((0.005 * np.sin(2 * np.pi * 220 * t)).astype("float32"))  # 약 -49dBFS
    assert not is_loud(np.zeros(100, dtype="float32"))


def test_operator_dismiss_restarts_deviation_check(sample_cues, silence):
    """오퍼레이터가 이탈 알림을 닫으면 이탈 판단을 다시 시작하고, 이미 끝난 알림이면 아무것도 안 함. 둘 다 회차 기록에 남음."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    off = ["아 오늘 비 진짜 많이 오네 여러분", "근데 이 차 너무 뜨거운데 정말로", "잠깐만 내가 무슨 말 하려고 했지"]
    msgs = []
    pipe = Pipeline(sample_cues, silence, FakeSTT([lines[0].text, lines[1].text] + off), msgs.append, speed=30,
                    deviate_after=0.1)
    rows = []
    pipe.record = lambda kind, **kw: rows.append((kind, kw))
    pipe.start()
    pipe.source.done.wait(timeout=10)
    time.sleep(0.3)
    [start] = [a for a in of(msgs, "deviation.alert") if not a.get("soft")]   # 먼저 보낸 약한 알림은 같은 since
    assert pipe.detector.deviating
    assert pipe.dismiss(start["since"]) is True
    assert not pipe.detector.deviating
    assert pipe.dismiss(start["since"]) is False
    pipe.stop()
    pipe.join(timeout=5)
    assert [kw["active"] for kind, kw in rows if kind == "dismiss"] == [True, False]


def _early_soft(sample_cues, msgs, deviate_after=30.0):
    """대사 입력으로 먼저 약한 알림까지만 (이탈 알림 기준은 길게)."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    lines = [c for c in sample_cues if c.type == "dialogue"]
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append, deviate_after=deviate_after,
                    detector_kw={"early_after_sec": 0.1})
    pipe.say(lines[0].text)
    pipe.say("아 오늘 비 진짜 많이 오네 여러분 우산 챙기셨어요")
    time.sleep(0.15)
    pipe.say("버스 정류장까지 뛰어오느라 숨이 다 차네요 정말로")
    [start] = of(msgs, "deviation.alert")
    assert start["return_cue_id"] is None and start.get("soft") and not pipe.detector.deviating
    return pipe, lines, start


def test_operator_jump_closes_early_soft_alert(sample_cues):
    """먼저 보낸 약한 알림 중에 위치를 맞추면 그 since 로 약한 복귀를 보낸다 (화면 카드가 닫히고 자동 넘기기가 다시 돔)."""
    msgs = []
    pipe, lines, start = _early_soft(sample_cues, msgs)
    assert pipe.jump_to(lines[5].id)
    back = of(msgs, "deviation.alert")[-1]
    assert back.pop("elapsed_ms") >= start["elapsed_ms"] >= 0
    assert back == {"type": "deviation.alert", "deviation_type": "adlib", "since": start["since"],
                    "return_cue_id": lines[5].id, "soft": True}
    assert pipe.detector.early_since is None


def test_operator_dismiss_early_soft_alert(sample_cues):
    """먼저 보낸 약한 알림을 닫으면 판단을 다시 시작한다. 이어지는 이탈은 새 since 로 알림 (화면은 닫은 since 를 숨김).
    닫으면 '마지막으로 맞은 시각'도 지워서, 대본 줄이 다시 맞기 전에는 먼저 약한 알림 없이 이탈 알림 기준으로 알림."""
    msgs = []
    pipe, lines, start = _early_soft(sample_cues, msgs, deviate_after=0.3)
    assert pipe.dismiss(start["since"]) is True
    assert pipe.detector.early_since is None and pipe.detector.since is None
    pipe.say("잠깐만 내가 무슨 말 하려고 했지 생각이 안 나네")
    time.sleep(0.35)
    pipe.say("아무튼 오늘 공연 와 주셔서 정말 고맙습니다 여러분")
    again = of(msgs, "deviation.alert")[-1]
    assert again["return_cue_id"] is None and again["since"] != start["since"] and not again.get("soft")


def test_detector_settings_reach_pipeline(sample_cues, silence):
    """HELPER_DETECT 설정이 감지기에 들어가고, deviate_after_sec 를 거기 적으면 DEVIATE_AFTER_SEC 보다 먼저."""
    pipe = Pipeline(sample_cues, silence, FakeSTT([]), print, deviate_after=2.0,
                    detector_kw={"early_after_sec": 0, "deviate_after_sec": 3.0})
    assert pipe.detector.early_after_ms == 0 and pipe.detector.after_ms == 3000


def test_song_hop_sends_fewer_chunks_on_lyric_lines(sample_cues, silence):
    """노래 구간 간격 (HELPER_SONG_HOP_SEC): 추적 위치가 가사 줄이면 그 간격으로만 보낸다. 대사 줄이면 원래 간격."""
    lyric = next(c for c in sample_cues if c.type == "lyric")
    dialogue = next(c for c in sample_cues if c.type == "dialogue")

    def sent(start_id, song_hop):
        stt = FakeSTT([])
        pipe = Pipeline(sample_cues, silence[:16000 * 12], stt, [].append, speed=30, chunk_sec=3.0, hop_sec=1.5,
                        song_hop_sec=song_hop, aligner_kw={"start_id": start_id})
        pipe.start()
        pipe.source.done.wait(timeout=5)
        time.sleep(0.3)
        pipe.stop()
        pipe.join(timeout=5)
        return len(pipe.records)

    assert sent(lyric.id, 3.0) < sent(lyric.id, None) - 2         # 12초: 1.5초마다 8번 → 3초마다 4번 안팎
    assert sent(dialogue.id, 3.0) == sent(dialogue.id, None)       # 대사 줄에서는 그대로
    assert Pipeline(sample_cues, silence, FakeSTT([]), print, hop_sec=1.5, song_hop_sec=1.0).song_hop_sec is None


def test_pause_closes_open_deviation_and_restarts_check(sample_cues):
    """음성인식을 멈추면 열려 있던 이탈 알림을 약한 복귀로 닫고(화면 카드가 남지 않게), 다시 켜면 이탈 판단을 새로 시작한다."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append, deviate_after=0.2)
    pipe.say(lines[0].text)
    pipe.say("아 오늘 비 진짜 많이 오네 여러분 우산 챙기셨어요")
    time.sleep(0.3)
    pipe.say("버스 정류장까지 뛰어오느라 숨이 다 차네요 정말로")
    start = of(msgs, "deviation.alert")[-1]
    assert start["return_cue_id"] is None
    pipe.set_listening(False)
    back = of(msgs, "deviation.alert")[-1]
    assert back["since"] == start["since"] and back["return_cue_id"] == lines[0].id and back["soft"] is True
    assert not pipe.detector.deviating and pipe.detector.since is None
    pipe.set_listening(True)
    assert pipe.detector.since is None
    n = len(of(msgs, "deviation.alert"))
    pipe.set_listening(True)                                  # 같은 상태로 다시 보내도 아무것도 안 함
    assert len(of(msgs, "deviation.alert")) == n


def test_paused_listening_sends_no_chunks(sample_cues, silence):
    """음성인식 멈춤 (listen.set on=false): 소리는 받아도 인식 요청을 보내지 않는다 (서버 마이크 · 녹음 파일 회차의 요금).
    다시 켜면 그때부터 보낸다."""
    stt = FakeSTT([])
    pipe = Pipeline(sample_cues, silence[:16000 * 12], stt, [].append, speed=30, chunk_sec=3.0, hop_sec=1.5)
    pipe.set_listening(False)
    pipe.start()
    pipe.source.done.wait(timeout=5)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    assert pipe.records == [] and pipe.stats["paused"] >= 6

    stt = FakeSTT([])
    pipe = Pipeline(sample_cues, silence[:16000 * 12], stt, [].append, speed=30, chunk_sec=3.0, hop_sec=1.5)
    pipe.set_listening(False)
    pipe.set_listening(True)
    pipe.start()
    pipe.source.done.wait(timeout=5)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    assert len(pipe.records) >= 7 and pipe.stats["paused"] == 0


def test_lead_pace_sends_the_next_line_as_unsure(sample_cues, monkeypatch):
    """lead_pace: 심박마다 지금 줄을 다 말했을 것 같으면 다음 줄을 불확실로 보낸다 (자동 송출은 안 따라감). 지연 표시는 마지막 값 그대로.
    알림이 떠 있거나 음성인식을 멈춘 동안, 다시 켠 뒤 아직 못 들었을 때는 안 보낸다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs, rows = [], []
    pipe = Pipeline(sample_cues, np.zeros(16000, dtype="float32"), FakeSTT([]), msgs.append, aligner_kw={"lead_pace": 1},
                    record=lambda kind, **f: rows.append((kind, f)))
    now = [5.0]
    monkeypatch.setattr(pipe.source, "now_audio", lambda: now[0])
    pipe.jump_to(lines[4].id)
    pipe._handle(lines[4].text, 3.0, lines[4].text, 0.0)
    now[0] = 20.0
    pipe.detector.early_since = 1                                   # 먼저 보낸 약한 알림이 떠 있음
    pipe._lead()
    pipe.detector.early_since = None
    assert of(msgs, "position.update")[-1]["cue_id"] == lines[4].id
    pipe._lead()
    pipe._lead()
    heard, lead = of(msgs, "position.update")[-2:]
    assert (heard["cue_id"], lead["cue_id"]) == (lines[4].id, lines[5].id)
    assert heard["confidence"] >= 0.6 > lead["confidence"]
    assert lead["latency_ms"] == heard["latency_ms"] == 2000 and lead["transcript"] == ""
    assert [f for k, f in rows if k == "lead"] == [{"t": 20.0, "cue": lines[4].id, "shown": lines[5].id}]
    pipe._handle(lines[5].text, 22.0, lines[5].text, 19.0)          # 실제로 들으면 확실한 줄로 다시 보냄
    assert of(msgs, "position.update")[-1]["cue_id"] == lines[5].id and of(msgs, "position.update")[-1]["confidence"] >= 0.6
    n = len(of(msgs, "position.update"))
    pipe.set_listening(False)
    now[0] = 90.0
    pipe._lead()
    pipe.set_listening(True)
    pipe._lead()
    assert len(of(msgs, "position.update")) == n


def test_led_line_is_marked_with_the_line_really_heard(sample_cues, monkeypatch):
    """화면 줄이 앞당긴 줄인 동안의 위치 메시지에는 모두 lead 와 실제로 들은 줄 · 그 줄의 신뢰도가 붙는다. 앞당긴 줄은 늘 0.5 이하라,
    추적이 진짜로 불확실해진 것은 heard_confidence 로만 알 수 있다. 실제로 들었거나 위치를 맞추면 떨어진다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, np.zeros(16000, dtype="float32"), FakeSTT([]), msgs.append, aligner_kw={"lead_pace": 1})
    monkeypatch.setattr(pipe.source, "now_audio", lambda: 90.0)
    last = lambda: {k: v for k, v in of(msgs, "position.update")[-1].items() if k in ("cue_id", "confidence", "lead", "heard_id", "heard_confidence")}
    pipe._handle(lines[4].text, 3.0, lines[4].text, 0.0)
    sure = last()
    assert sure["cue_id"] == lines[4].id and sure["confidence"] >= 0.8 and "lead" not in sure
    pipe._lead()
    led = {"cue_id": lines[5].id, "confidence": 0.5, "lead": True, "heard_id": lines[4].id, "heard_confidence": sure["confidence"]}
    assert last() == led
    pipe._handle(lines[4].text, 6.0, lines[4].text, 3.0)            # 같은 줄을 또 들음: 화면 줄은 앞당긴 그대로
    assert last() == led
    n = len(msgs)
    pipe._handle(lines[12].text, 9.0, lines[12].text, 6.0)          # 멀리 있는 줄이 들림: 큰 이동 후보로 두고 기다림
    assert len(msgs) > n and pipe.aligner.pending
    assert last() == {**led, "heard_confidence": 0.5}
    pipe._handle(lines[5].text, 12.0, lines[5].text, 9.0)           # 앞당긴 줄을 실제로 들음
    assert last()["cue_id"] == lines[5].id and last()["confidence"] >= 0.8 and "lead" not in last() and "heard_id" not in last()
    pipe._lead()
    assert last()["lead"] and last()["heard_id"] == lines[5].id
    pipe.jump_to(lines[5].id)
    assert last() == {"cue_id": lines[5].id, "confidence": 1.0}


def test_lead_pace_works_from_the_heartbeat(sample_cues):
    """회차를 실제로 돌려도 심박이 앞당긴다. 켜지 않으면 들은 줄만 간다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    audio = np.full(16000 * 75, 0.3, dtype="float32")               # 30배속으로 2.5초
    for kw, want in (({}, [lines[0].id]), ({"lead_pace": 1}, [lines[0].id, lines[1].id])):
        msgs, _ = run(sample_cues, audio, [lines[0].text], aligner_kw=kw)
        assert [m["cue_id"] for m in of(msgs, "position.update")] == want
        assert [m.get("lead") for m in of(msgs, "position.update")] == [None, True][:len(want)]


def test_echo_pace_sends_guessed_line_as_unsure(sample_cues):
    """힌트 베끼기가 이어지면(echo_pace) 짐작한 화면 줄을 불확실로, 인식 글자 없이 보낸다 (자동 송출 안 함, 베낀 글자는 안 띄움)."""
    from engine.audio_input import SR

    lines = [c for c in sample_cues if c.type == "dialogue"]
    echo = " ".join(c.text for c in lines[4:8])
    loud = np.full(SR * 15, 0.3, dtype="float32")              # 소리 큼 (is_loud)
    msgs, _ = run(sample_cues, loud, [lines[4].text, lines[4].text] + [echo] * 12, chunk_sec=2.5, hop_sec=1.0,
                  stt_workers=1, aligner_kw={"echo_pace": 4, "echo_loud": 1})
    ups = of(msgs, "position.update")
    guessed = [m for m in ups if m["cue_id"] != lines[4].id]
    assert guessed and all(m["confidence"] < 0.6 and m["transcript"] == "" for m in guessed)
    assert all(m["transcript"] != echo for m in ups)


def test_late_result_after_pause_opens_no_alert(sample_cues):
    """음성인식을 멈춘 뒤 늦게 온 결과(이미 보낸 요청)는 이탈 알림을 새로 열지 않는다. 예전에는 다시 켜도 안 닫혀서 카드와
    자동 넘기기 멈춤이 남았음. 화면 줄은 그대로 따라가고, 다시 켠 뒤의 애드리브는 알린다."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    chat = "자 여러분 여기서 잠깐 쉬는 시간을 갖겠습니다"
    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append)
    pipe.say(lines[0].text)
    pipe.set_listening(False)
    pipe._handle(lines[1].text, 1.0, lines[1].text)
    pipe._handle(chat, 2.0, chat)
    assert of(msgs, "position.update")[1]["cue_id"] == lines[1].id
    assert pipe.jump_to(lines[1].id)                            # 멈춘 동안 위치를 맞춰도 없는 알림을 닫지 않음
    pipe.set_listening(True)
    pipe.say(lines[2].text)
    assert of(msgs, "deviation.alert") == []
    pipe.say(chat)
    assert [m["return_cue_id"] for m in of(msgs, "deviation.alert")] == [None]


def test_operator_jump_to_untracked_line_goes_to_the_line_before(sample_cues):
    """대본 목록에서 음향 · 안내 · 암전 줄을 눌러 위치를 맞추면 바로 앞의 추적하는 줄로 간다 (예전에는 아무 일도 안 일어남)."""
    from engine.audio_input import TextSource
    from engine.pipeline import TypedInput

    msgs = []
    pipe = Pipeline(sample_cues, TextSource(), TypedInput(), msgs.append)
    before = first = next(c.id for c in sample_cues if c.type in ("dialogue", "lyric"))   # 앞에 추적하는 줄이 없으면 첫 줄
    for c in sample_cues:
        before = c.id if c.type in ("dialogue", "lyric") else before
        assert pipe.jump_to(c.id) and msgs[-1]["cue_id"] == before == pipe.aligner.current.id
    assert sample_cues[0].id != first and {c.type for c in sample_cues} >= {"sound", "notice"}
    assert not pipe.jump_to(99999)


def test_tracking_goes_on_when_session_log_cannot_be_written(sample_cues, silence, tmp_path, caplog):
    """디스크가 꽉 차서 회차 기록을 못 써도 추적은 이어진다 (예전에는 인식 스레드가 말없이 죽어 화면 줄이 멈췄음).
    경고는 한 번만. 다시 쓸 수 있으면 이어서 남긴다."""
    from engine.session_log import SessionLog

    record = SessionLog(tmp_path / "s.jsonl")
    real, full = record._f, [False]

    class Disk:
        closed = property(lambda self: real.closed)

        def write(self, line):
            if full[0]:
                raise OSError(28, "No space left on device")
            real.write(line)

        def flush(self):
            real.flush()

        def close(self):
            real.close()
            if full[0]:
                raise OSError(28, "No space left on device")

    record._f = Disk()
    record("start")
    full[0] = True
    lines = [c for c in sample_cues if c.type == "dialogue"]
    msgs, _ = run(sample_cues, silence, [c.text for c in lines[:5]], record=record)
    assert [m["cue_id"] for m in of(msgs, "position.update")] == [c.id for c in lines[:5]]
    assert sum("회차 기록" in r.message for r in caplog.records) == 1 and real.closed

    again = SessionLog(tmp_path / "s.jsonl")
    again._failed = True
    again("end")
    again.close()
    assert not again._failed and len((tmp_path / "s.jsonl").read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.parametrize("mode", ["chunk", "stream"])
def test_failures_after_stop_are_not_sent(sample_cues, silence, mode):
    """회차를 끝낸 뒤 늦게 실패한 요청은 화면에 알리지 않는다 (시작 화면이나 다음 회차에 오류가 떴음)."""
    class Down(STTEngine):
        key = label = "down"
        workers = 4

        def __init__(self):
            self.mode, self.go, self.asked = mode, threading.Event(), threading.Semaphore(0)

        def transcribe(self, audio, hints=None):
            self.asked.release()
            self.go.wait(5)
            raise ConnectionError("network down")

        def stream(self, frames, hints=None):
            yield {"text": self.transcribe(None), "final": True}

    msgs, stt = [], Down()
    pipe = Pipeline(sample_cues, silence, stt, msgs.append, speed=30, chunk_sec=3.0, hop_sec=1.0)
    pipe.start()
    for _ in range(4 if mode == "chunk" else 1):
        assert stt.asked.acquire(timeout=5)
    pipe.stop()
    stt.go.set()
    pipe.join(timeout=5)
    time.sleep(0.2)
    assert of(msgs, "engine.error") == []
