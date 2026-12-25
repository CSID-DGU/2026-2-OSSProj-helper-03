import time

import pytest
from conftest import FakeSTT

from engine.aligner import Step
from engine.cue_loader import Cue
from engine.deviation import BASELINE, START_TYPE, DeviationDetector
from engine.pipeline import Pipeline

CUE = Cue(1, 1, "dialogue", "", "가나다라마바")
LINES = tuple(Cue(i, i, "dialogue", "", f"지나친 대사 {i}번") for i in (90, 91, 92))


def miss(status="miss"):
    return Step(status, CUE, 30)


def move(cue_id=1, skipped=0, again=False, ctype="dialogue"):
    return Step("move", Cue(cue_id, cue_id, ctype, "", "x"), 90, skipped=LINES[:skipped], again=again)


def quiet():
    return Step("skip", CUE)


def test_no_alert_before_time():
    d = DeviationDetector(deviate_after_sec=6)
    assert d.update(miss(), 0, 0) is None
    assert d.update(miss(), 0, 3000) is None   # 3초: 아직


def test_alert_after_time_then_return_with_type():
    d = DeviationDetector(deviate_after_sec=6)
    d.update(move(), 4, 0)                      # 마지막으로 맞은 위치 = 4
    d.update(miss(), 4, 1000)
    start = d.update(miss(), 4, 7000)
    assert start and start.deviation_type == START_TYPE and start.return_cue_id is None
    assert start.since == 1000
    assert d.update(miss(), 4, 9000) is None    # 이탈 중에는 다시 안 보냄
    back = d.update(move(7, skipped=2), 7, 10000)   # 안 들린 대사 2개를 지나쳐 돌아옴 = 누락
    assert back.deviation_type == "skip" and back.return_cue_id == 7 and back.since == 1000


@pytest.mark.parametrize("ret_idx, skipped, kind", [(5, 0, "adlib"), (4, 0, "adlib"), (2, 0, "repeat"),
                                                    (6, 2, "skip"), (6, 0, "adlib")])
def test_return_type(ret_idx, skipped, kind):
    d = DeviationDetector(deviate_after_sec=1)
    d.update(move(), 4, 0)
    d.update(miss(), 4, 0)
    assert d.update(miss(), 4, 2000) is not None
    assert d.update(move(ret_idx, skipped), ret_idx, 3000).deviation_type == kind


def test_silence_and_song_do_not_trigger():
    d = DeviationDetector(deviate_after_sec=1, song_after_sec=0)
    for t in (0, 2000, 4000):
        assert d.update(quiet(), 0, t) is None
        assert d.update(miss(), 0, t, hold=True) is None


def test_states():
    d = DeviationDetector(deviate_after_sec=2)
    assert d.state == "normal"
    d.update(miss(), 0, 0)
    assert d.state == "suspect"
    d.update(miss("lost"), 0, 1000)
    assert d.state == "searching"
    d.update(miss("lost"), 0, 2500)
    assert d.state == "deviating"
    d.update(move(2), 1, 3000)
    assert d.state == "normal"
    d.update(Step("miss", CUE, 62, Cue(50, 50, "lyric", "", "x")), 1, 4000, hold=True)
    assert d.state == "song"


def test_silence_clears_suspicion():
    """말이 끊긴 사이는 이탈 시간에 넣지 않는다: 의심 → 4초 넘게 조용 → 입력 없음 → 다시 처음부터.
    (keep_on_quiet 를 끈 예전 동작. 켜면 안 맞는 말 두 번 뒤 deviate_after 초가 지났을 때 이탈: test_keep_on_quiet_counts_through_empty_results)"""
    d = DeviationDetector(deviate_after_sec=3, silence_sec=4, keep_on_quiet=False)
    d.update(miss(), 0, 0)
    d.update(miss(), 0, 1000)
    for t in range(2000, 7000, 1000):
        assert d.update(quiet(), 0, t) is None
    assert d.state == "no_input"
    assert d.update(miss(), 0, 7000) is None    # 1차 감지기라면 0초부터 7초 = 이탈로 봤을 것
    assert d.state == "suspect" and d.since == 7000


def test_quiet_level_tick_sets_no_input():
    d = DeviationDetector(silence_sec=4)
    d.update(miss(), 0, 0)
    for t in range(0, 6000, 1000):
        d.tick(t, 0.0)
    assert d.state == "no_input" and d.since is None
    d.tick(7000, 0.5)                           # 소리가 다시 들어와도 다음 인식까지 상태는 그대로
    assert d.state == "no_input"


def test_tick_does_not_end_deviation():
    d = DeviationDetector(deviate_after_sec=1, silence_sec=2)
    d.update(miss(), 0, 0)
    assert d.update(miss(), 0, 1000) is not None
    for t in range(1000, 6000, 1000):
        d.tick(t, 0.0)
    assert d.state == "deviating"               # 복귀 알림은 대본과 다시 맞을 때만


def test_skip_without_deviation_alerts_once_with_return_cue():
    """누락은 바로 알림 하나. skip_confirm=True 면 다음에 맞은 위치가 그 자리거나 앞일 때(확인) 알림
    (기본은 끔: 짧은 조각으로 안 들린 줄을 건너뛰는 이동은 추적기가 먼저 확인함, Aligner short_skip)."""
    d = DeviationDetector()
    d.update(move(1), 0, 0)
    alert = d.update(move(5, skipped=2), 4, 1500)
    assert alert.deviation_type == "skip" and alert.return_cue_id == 5 and alert.since == 0
    assert d.state == "normal"
    assert d.update(move(6), 5, 3000) is None
    wait = DeviationDetector(skip_confirm=True)
    wait.update(move(1), 0, 0)
    assert wait.update(move(5, skipped=2), 4, 1500) is None
    alert = wait.update(move(5), 4, 2500)
    assert alert and alert.deviation_type == "skip" and alert.return_cue_id == 5


def test_skip_cancelled_when_tracker_comes_back():
    """추적기가 앞줄 끝무렵 다음 줄들로 미리 뛰었다가 바로 앞줄 중간으로 돌아오면 누락 · 반복 알림 모두 없음."""
    d = DeviationDetector(skip_confirm=True)
    d.update(move(1), 0, 0)
    assert d.update(move(5, skipped=2), 4, 1500) is None
    assert d.update(back(1, 10), 0, 2500) is None
    assert d.update(move(5), 4, 4000) is None


def test_one_unheard_line_is_not_a_skip():
    d = DeviationDetector()
    d.update(move(1), 0, 0)
    assert d.update(move(4, skipped=1), 3, 1500) is None


def test_skip_into_song_alerts_but_catching_up_after_song_does_not():
    d = DeviationDetector()
    d.update(move(1), 0, 0)
    alert = d.update(move(5, skipped=2, ctype="lyric"), 4, 1500, hold=True)   # 대사 두 줄을 건너뛰고 노래로
    assert alert and alert.deviation_type == "skip" and alert.return_cue_id == 5
    d.update(move(6, ctype="lyric"), 5, 3000, hold=True)
    assert d.update(move(10, skipped=3), 9, 4500) is None    # 노래에서 나올 때 따라잡는 이동은 누락이 아님


def test_repeat_back_to_heard_line():
    d = DeviationDetector()
    d.update(move(5), 5, 0)
    alert = d.update(move(3, again=True), 3, 1500)
    assert alert.deviation_type == "repeat" and alert.return_cue_id == 3
    d.update(move(6), 6, 3000)
    assert d.update(move(5, again=False), 5, 4500) is None   # 들은 적 없는 큐로 돌아감 = 추적기 보정


def test_baseline_types_by_distance():
    d = DeviationDetector(**BASELINE)
    d.update(move(), 4, 0)
    assert d.update(move(8, skipped=3), 8, 1000) is None     # 1차 감지기는 이탈 없이는 알림 없음
    d.update(miss(), 8, 2000)
    assert d.update(miss(), 8, 8000) is not None
    assert d.update(move(11), 11, 9000).deviation_type == "skip"


def test_lyric_like_miss_counts_as_song():
    """현재 큐는 대사인데 들린 말이 가사와 꽤 비슷하면 노래가 시작된 것으로 보고 알림을 보류한다."""
    d = DeviationDetector(deviate_after_sec=1)
    lyric = Cue(50, 50, "lyric", "", "x")
    for t in (0, 1500, 3000):
        assert d.update(Step("miss", CUE, 62, lyric), 0, t) is None
    assert d.state == "song"
    assert d.update(Step("miss", CUE, 40, lyric), 0, 4500) is None   # 가사와도 안 비슷하면 다시 의심
    assert d.state == "suspect"


def run_pipeline(cues, audio, texts):
    msgs = []
    pipe = Pipeline(cues, audio, FakeSTT(texts), msgs.append, speed=30)
    pipe.start()
    pipe.source.done.wait(timeout=10)
    time.sleep(0.3)
    pipe.stop()
    pipe.join(timeout=5)
    return [m for m in msgs if m["type"] == "deviation.alert"], pipe


def test_pipeline_skip_is_one_alert_with_return_cue(sample_cues, silence):
    """대사 두 줄을 건너뛰면 기다리지 않고 복귀 큐가 채워진 누락 알림 하나만 간다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    alerts, pipe = run_pipeline(sample_cues, silence, [lines[0].text, lines[1].text, lines[4].text, lines[5].text])
    assert [(a["deviation_type"], a["return_cue_id"]) for a in alerts] == [("skip", lines[4].id)]
    assert pipe.detector.state in ("normal", "no_input")


def test_pipeline_in_order_has_no_alert(sample_cues, silence):
    lines = [c for c in sample_cues if c.type == "dialogue"]
    alerts, _ = run_pipeline(sample_cues, silence, [c.text for c in lines[:8]])
    assert alerts == []


def test_passing_unheard_lines_after_long_gap_is_not_a_skip():
    """오래 아무것도 안 맞다가 앞으로 가면, 인식이 놓쳤을 수 있어 누락으로 보지 않는다."""
    d = DeviationDetector(skip_recent_sec=10)
    d.update(move(1), 0, 0)
    assert d.update(move(5, skipped=2), 4, 30000) is None


def test_near_miss_on_current_line_is_not_evidence():
    """인식이 조금 틀려 점수가 기준(65)보다 약간 낮아도, 가리킨 곳이 현재 · 다음 큐면 이탈로 세지 않는다 (near_score 70 넘을 때).
    11/30 진짜 목소리 애드리브가 앞뒤 줄과 낱말이 겹쳐 55 ~ 65점으로 빠져서 기준을 55 → 70 으로 올림."""
    d = DeviationDetector(deviate_after_sec=1)
    nxt = Cue(2, 2, "dialogue", "", "x")
    for t in (0, 1500, 3000):
        assert d.update(Step("miss", CUE, 72, nxt), 0, t) is None
    assert d.state == "normal"
    loose = DeviationDetector(deviate_after_sec=1)
    loose.update(Step("miss", CUE, 62, nxt), 0, 0)
    assert loose.update(Step("miss", CUE, 62, nxt), 0, 1500).deviation_type == "adlib"   # 62점은 이제 이탈 근거
    d = DeviationDetector(deviate_after_sec=1)
    for t in (0, 1500, 3000):
        assert d.update(Step("miss", CUE, 72, nxt), 0, t) is None
    assert d.state == "normal"
    far = Cue(9, 9, "dialogue", "", "x")
    d.update(Step("miss", CUE, 62, far), 0, 4500)
    assert d.state == "suspect"


def test_deviation_metrics_match_alerts_to_truth(sample_cues):
    """eval/deviation_eval: 정답 구간 안 알림은 찾음 · 지연 · 복귀 표시 시간, 밖은 잘못된 알림."""
    from engine.deviation import Alert
    from eval.deviation_eval import score

    lines = [c for c in sample_cues if c.type == "dialogue"]
    truth = [{"type": "adlib", "start_sec": 10.0, "end_sec": 18.0, "return_cue_id": lines[3].id},
             {"type": "skip", "start_sec": 40.0, "end_sec": 40.0, "return_cue_id": lines[8].id}]
    alerts = [(15.0, Alert("adlib", 11000, None)), (20.0, Alert("adlib", 11000, lines[3].id)),   # 애드리브 시작 · 복귀
              (43.0, Alert("skip", 41000, lines[9].id)),                                          # 누락 (복귀 큐 1칸 차이)
              (70.0, Alert("adlib", 66000, None))]                                                # 정답에 없음
    res = score(alerts, truth, sample_cues)
    a, s = res["rows"]
    assert a["found"] and a["delay"] == 5.0 and a["ret_time"] == 2.0 and a["type_ok"] and a["ret_ok"]
    assert s["found"] and s["delay"] == 3.0 and s["type_ok"] and s["ret_ok"]
    assert len(res["false"]) == 1 and res["false"][0]["t0"] == 70.0


def walk(d, *ids, dt=1000):
    """대본대로 한 줄씩 진행 (한 번에 1큐)."""
    for k, i in enumerate(ids):
        d.update(move(i), i, k * dt)


def back(cue_id, head):
    """들었던 앞 줄로 돌아감. head = 맞은 말이 그 줄 처음에서 몇 자모 뒤부터인가."""
    return Step("move", Cue(cue_id, cue_id, "dialogue", "", "x"), 90, again=True, head=head)


def test_bounce_back_to_middle_of_line_is_not_repeat():
    """짧은 말에 2큐 넘게 앞으로 갔다가 바로 원래 줄 중간으로 돌아옴 = 추적기 보정 (2차 데이터 16초)."""
    d = DeviationDetector()
    walk(d, 1, 2, 3)
    d.update(move(5), 5, 3000)
    assert d.update(back(3, head=10), 3, 4000) is None


def test_bounce_back_to_line_in_between_is_not_repeat():
    """앞으로 건너뛴 사이 줄로 돌아옴 (2차 데이터 707초)."""
    d = DeviationDetector()
    walk(d, 1, 2, 3)
    d.update(move(6), 6, 3000)
    assert d.update(back(4, head=0), 4, 5000) is None


def test_restarting_the_line_after_a_jump_is_repeat():
    """앞으로 갔다 돌아와도 그 줄을 처음부터 다시 말하면 반복 (이탈 녹음 B1)."""
    d = DeviationDetector()
    walk(d, 1, 2)
    d.update(move(4), 4, 2000)
    alert = d.update(back(2, head=0), 2, 5500)
    assert alert.deviation_type == "repeat" and alert.return_cue_id == 2


def test_bounce_only_right_after_the_jump():
    d = DeviationDetector()
    walk(d, 1, 2, 3)
    d.update(move(5), 5, 3000)
    alert = d.update(back(3, head=10), 3, 9500)   # 앞으로 간 지 6초 넘음
    assert alert.deviation_type == "repeat"
    off = DeviationDetector(bounce_sec=0)
    walk(off, 1, 2, 3)
    off.update(move(5), 5, 3000)
    assert off.update(back(3, head=10), 3, 4000).deviation_type == "repeat"


def test_repeat_while_staying_on_the_line():
    """추적기가 같은 줄에 머물러도 반복이 확인되면(Step.again, repeat_confirm) 반복 알림."""
    d = DeviationDetector()
    d.update(move(5), 5, 0)
    alert = d.update(Step("stay", Cue(5, 5, "dialogue", "", "x"), 90, again=True), 5, 1500)
    assert alert.deviation_type == "repeat" and alert.return_cue_id == 5


def test_keep_on_quiet_counts_through_empty_results():
    """안 맞는 말이 두 번 나온 뒤 빈 인식(음악, 쉼)이 끼어도, 4초 넘게 조용하지 않으면 3초가 지났을 때 이탈 (keep_on_quiet)."""
    for keep, expect in ((False, None), (True, "adlib")):
        d = DeviationDetector(deviate_after_sec=3, keep_on_quiet=keep)
        d.update(move(1), 1, 0)
        d.update(miss(), 1, 1000)
        d.update(miss(), 1, 2000)
        assert d.update(quiet(), 1, 3000) is None                 # 아직 2초
        alert = d.update(quiet(), 1, 4100)
        assert (alert.deviation_type if alert else None) == expect
        if alert:
            assert alert.since == 1000 and not alert.soft


def stay(cue):
    return Step("stay", cue, 90)


def test_line_overrun_gives_soft_alert_until_next_line():
    """줄 길이 초과: 8음절 대사(4음절/초면 2초)를 여유 4초 넘게, 6초 넘게 말하면 약한 알림. 같은 줄은 끝이 아니고 다음 줄로 가야 복귀."""
    line, nxt = Cue(5, 5, "dialogue", "", "가나다라 마바사아"), Cue(6, 6, "dialogue", "", "다음 줄")
    d = DeviationDetector(overrun_rate=4.0, overrun_margin_sec=4.0)
    assert d.update(Step("move", line, 90), 5, 0) is None
    alerts = [d.update(stay(line), 5, t * 1000) for t in range(1, 8)]
    start = [a for a in alerts if a]
    assert len(start) == 1 and start[0].soft and start[0].return_cue_id is None and alerts.index(start[0]) == 6   # 7초째
    assert d.update(stay(line), 5, 8000) is None                   # 같은 줄을 다시 맞춰도 안 끝남
    back = d.update(Step("move", nxt, 90), 6, 9000)
    assert back.deviation_type == "adlib" and back.return_cue_id == 6 and back.soft


def test_line_overrun_off_in_song_and_by_default():
    line = Cue(7, 7, "lyric", "", "가나다라 마바사아")
    d = DeviationDetector(overrun_rate=4.0)
    d.update(Step("move", line, 90), 7, 0, hold=True)
    assert all(d.update(stay(line), 7, t * 1000, hold=True) is None for t in range(1, 15))
    plain = Cue(8, 8, "dialogue", "", "가나다라 마바사아")
    off = DeviationDetector(overrun_rate=0.0)
    off.update(Step("move", plain, 90), 8, 0)
    assert all(off.update(stay(plain), 8, t * 1000) is None for t in range(1, 15))


def test_unlike_lyrics_in_song_gives_soft_alert():
    """노래 구간(추적기가 가사 줄)에서 가사와 안 비슷한 말이 4초 넘게 이어지면 약한 알림, 다음 줄로 가면 약한 복귀 알림.
    가사와 비슷한 말은 노래로 보고, song_after_sec=0 이면 예전처럼 노래 중에는 알림을 보류한다."""
    d = DeviationDetector()
    assert d.update(miss(), 0, 0, hold=True) is None
    assert d.update(miss(), 0, 3000, hold=True) is None     # 대사라면 2초에 알림이지만 노래 중은 아직 (배포본 확인의 3초 경우)
    alert = d.update(miss(), 0, 4000, hold=True)
    assert alert and alert.soft and alert.return_cue_id is None and alert.since == 0
    ret = d.update(move(2), 1, 6000)
    assert ret and ret.soft and ret.return_cue_id == 2
    lyric = Cue(50, 50, "lyric", "", "x")
    like = DeviationDetector()
    assert all(like.update(Step("miss", CUE, 62, lyric), 0, t * 1000, hold=True) is None for t in range(8))
    off = DeviationDetector(song_after_sec=0)
    assert all(off.update(miss(), 0, t * 1000, hold=True) is None for t in range(8))


def test_back_to_start_of_line_entered_midway_is_not_repeat():
    """줄 중간으로 들어온 뒤(앞부분은 아직 안 들음) 짧은 말에 앞으로 뛰었다가 그 줄 처음으로 돌아오면 반복이 아님.
    처음부터 들었던 줄로 돌아와 처음부터 다시 말하면 반복 (test_restarting_the_line_after_a_jump_is_repeat)."""
    d = DeviationDetector()
    d.update(move(1), 0, 0)
    d.update(Step("move", Cue(2, 2, "dialogue", "", "x"), 90, head=13), 1, 1000)   # 2번 줄 중간으로 들어옴
    d.update(move(5), 4, 2000)                                                     # 짧은 말에 3줄 앞으로
    assert d.update(back(2, 0), 1, 3000) is None


def test_early_soft_alert_then_same_deviation_alert():
    """결과가 1초마다(chirp): 안 맞는 말이 두 번, 1초 이어지면 먼저 약한 알림('확인 필요'), 2초가 되면 같은 since 로 이탈 알림.
    이탈 알림의 시각과 내용은 먼저 약한 알림을 끈 것(early_after_sec=0, 예전)과 같다."""
    got = {}
    for early in (1.0, 0.0):
        d = DeviationDetector(early_after_sec=early)
        got[early] = [d.update(move(1), 1, 0)] + [d.update(miss(), 1, t) for t in (1000, 2000, 3000)]
        back = d.update(move(2), 2, 4000)
        assert back.deviation_type == "adlib" and back.return_cue_id == 2 and back.since == 1000 and not back.soft
    soft = got[1.0][2]
    assert soft and soft.soft and soft.return_cue_id is None and soft.since == 1000
    assert got[0.0][2] is None
    for alerts in got.values():
        assert alerts[3] and not alerts[3].soft and alerts[3].since == 1000 and alerts[3].return_cue_id is None


def test_early_soft_alert_returns_softly_when_short():
    """짧은 애드리브: 먼저 약한 알림을 낸 뒤 이탈 알림 기준 전에 대본으로 돌아오면 약한 복귀 알림 (화면 기록은 '(확인)')."""
    d = DeviationDetector()
    d.update(move(1), 1, 0)
    d.update(miss(), 1, 1000)
    start = d.update(miss(), 1, 2000)
    assert start.soft and start.return_cue_id is None and start.since == 1000
    back = d.update(move(2), 2, 2500)
    assert back.soft and back.deviation_type == "adlib" and back.return_cue_id == 2 and back.since == 1000
    assert d.update(move(3), 3, 3500) is None


def test_slow_results_one_miss_gives_soft_alert():
    """결과가 3초마다(whisper 3초 조각): 결과 하나가 이미 3초 분량이라 대본과 안 맞는 결과 한 번에 약한 알림,
    다음 결과도 안 맞으면 같은 since 로 이탈 알림. 첫 줄을 맞추기 전, 먼 줄 후보를 확인하는 중(pending)인 결과,
    slow_gap_sec=0 이면 약한 알림 없음."""
    d = DeviationDetector()
    for k, t in enumerate((0, 3000, 6000)):
        assert d.update(move(k + 1), k, t) is None
    start = d.update(miss(), 2, 9000)
    assert start and start.soft and start.since == 9000 and start.return_cue_id is None
    hard = d.update(miss(), 2, 12000)
    assert hard and not hard.soft and hard.since == 9000

    for kw, step in (({}, Step("pending", CUE, 30)), ({"slow_gap_sec": 0}, miss())):
        other = DeviationDetector(**kw)
        for k, t in enumerate((0, 3000, 6000)):
            other.update(move(k + 1), k, t)
        assert other.update(step, 2, 9000) is None
    first = DeviationDetector()
    for t in (0, 3000, 6000):
        first.update(quiet(), 0, t)
    assert first.update(miss(), 0, 9000) is None


def test_early_soft_alert_when_second_miss_comes_just_under_a_second():
    """결과가 1초마다라도 처리 시각이 흔들려 두 번째 안 맞는 결과가 0.95초 만에 올 수 있다. 기준 0.8초면 그때 약한 알림
    (1.0초였을 때는 한 박자 밀려 이탈 알림 때까지 아무것도 안 떴음)."""
    d = DeviationDetector()
    d.update(move(1), 1, 0)
    d.update(miss(), 1, 1000)
    soft = d.update(miss(), 1, 1950)
    assert soft and soft.soft and soft.since == 1000 and soft.return_cue_id is None
    old = DeviationDetector(early_after_sec=1.0)
    old.update(move(1), 1, 0)
    old.update(miss(), 1, 1000)
    assert old.update(miss(), 1, 1950) is None


def test_early_soft_alert_counts_sound_time_not_arrival():
    """인식 시간이 흔들려 소리로는 1초 떨어진 안 맞는 결과 두 번이 0.5초 간격으로 와도 약한 알림을 낸다. 앞 조각이 더 늦게
    와도 같다. 소리 시각이 0.8초에 못 미치면 안 냄. 이탈 알림(2초)은 예전처럼 온 시각으로 잰다."""
    for second in (12000, 10000):              # 뒤 조각 / 뒤늦게 온 앞 조각
        d = DeviationDetector()
        assert d.update(move(1), 1, 11000, audio_ms=9500) is None
        assert d.update(miss(), 1, 12400, audio_ms=11000) is None
        early = d.update(miss(), 1, 12900, audio_ms=second)
        assert early and early.soft and early.since == 12400
        assert d.update(miss(), 1, 14300, audio_ms=13000) is None
        hard = d.update(miss(), 1, 14400, audio_ms=13100)
        assert hard and not hard.soft and hard.since == 12400
    for kw in ({}, {"audio_ms": 11500}):       # 소리 시각을 안 주면 온 시각으로 / 소리로 0.5초
        d = DeviationDetector()
        d.update(move(1), 1, 11000, audio_ms=None if not kw else 9500)
        d.update(miss(), 1, 12400, audio_ms=None if not kw else 11000)
        assert d.update(miss(), 1, 12900 if not kw else 13900, **kw) is None


def test_no_early_soft_alert_from_late_results_after_return():
    """대본으로 돌아온 뒤에, 돌아오기 전의 안 맞는 결과 둘이 늦게 와도 약한 알림을 안 낸다 (떴다가 바로 닫혔음).
    돌아온 뒤의 새 말이면 낸다. 대본으로 설명 안 되는 긴 말은 늦게 와도 낸다."""
    def back(second):
        d = DeviationDetector()
        for t in (4000, 5000, 6000, 7000):                                 # 결과가 1초마다 옴
            assert d.update(move(1), 1, t, audio_ms=t - 1500) is None
        assert d.update(move(2), 2, 9500, audio_ms=8000) is None           # 돌아옴
        assert d.update(miss(), 2, 9600, audio_ms=6000) is None            # 그 전의 말이 늦게 옴
        return d, d.update(second, 2, 9700, audio_ms=7000)
    d, late = back(miss())
    assert late is None
    new = d.update(miss(), 2, 10500, audio_ms=9000)
    assert new and new.soft
    assert back(long_miss(extra=14))[1].soft


def test_pipeline_gives_detector_the_sound_time(sample_cues, silence, monkeypatch):
    """실시간 파이프라인도 조각 소리의 끝 시각을 감지기에 넘긴다."""
    seen, update = [], DeviationDetector.update

    def spy(self, step, idx, now_ms, hold=False, audio_ms=None):
        seen.append(audio_ms)
        return update(self, step, idx, now_ms, hold, audio_ms)
    monkeypatch.setattr(DeviationDetector, "update", spy)
    run_pipeline(sample_cues, silence, [c.spoken for c in sample_cues[:3]])
    assert seen and all(isinstance(t, int) for t in seen) and seen == sorted(seen) and 0 < seen[-1] <= len(silence) / 16


def test_early_soft_alert_closes_after_quiet():
    """먼저 보낸 약한 알림 뒤 5초(early_ttl) 동안 안 맞는 말이 없으면(조용해짐) 약한 복귀로 닫는다. 안 닫으면 화면 카드가
    떠 있고 자동 넘기기가 멈춘 채로 남았음. early_ttl_sec=0 이면 안 닫음.
    (keep_on_quiet 가 켜져 있으면 빈 결과가 이어질 때 2초에 이탈 알림으로 바뀜. 예전과 같은 동작이라 여기서는 끄고 만료만 봄)"""
    for ttl, closes in ((5.0, True), (0.0, False)):
        d = DeviationDetector(early_ttl_sec=ttl, silence_sec=0, keep_on_quiet=False)
        d.update(move(1), 1, 0)
        d.update(miss(), 1, 1000)
        assert d.update(miss(), 1, 2000).soft
        assert d.update(quiet(), 1, 5000) is None                # 3초: 아직
        back = d.update(quiet(), 1, 7100)
        if closes:
            assert back and back.soft and back.since == 1000 and back.return_cue_id == CUE.id
            assert d.early_since is None and d.update(quiet(), 1, 9000) is None
        else:
            assert back is None and d.early_since == 1000


def test_detector_settings_from_env_text():
    """HELPER_DETECT: 감지기 설정 덮어쓰기. 참 · 거짓은 1 / 0, 모르는 이름은 오류."""
    from engine.aligner import parse_settings
    kw = parse_settings("early_after_sec=0, keep_on_quiet=0, min_misses=3", DeviationDetector)
    assert kw == {"early_after_sec": 0.0, "keep_on_quiet": False, "min_misses": 3}
    d = DeviationDetector(**kw)
    assert d.early_after_ms == 0 and d.keep_on_quiet is False and d.min_misses == 3
    with pytest.raises(ValueError, match="HELPER_DETECT"):
        parse_settings("early_after=0", DeviationDetector)


def long_miss(extra=0, size=20, status="miss"):
    return Step(status, CUE, 30, extra=extra, size=size)


def test_one_miss_with_long_unexplained_text_gives_soft_alert():
    """결과가 1초마다(chirp)여도 안 맞는 결과 한 번의 글자 중 대본으로 설명 안 되는 구간이 extra_jamo(14) 이상이면 먼저 약한 알림.
    짧으면(13) 예전처럼 두 번째 안 맞는 결과를 기다리고, 노래 구간 · 먼 줄 후보 확인 중(pending) · extra_jamo=0 이면 안 뜸."""
    d = DeviationDetector()
    d.update(move(1), 1, 0)
    soft = d.update(long_miss(extra=14), 1, 1000)
    assert soft and soft.soft and soft.since == 1000 and soft.return_cue_id is None
    hard = d.update(long_miss(extra=14), 1, 3000)
    assert hard and not hard.soft and hard.since == 1000          # 이탈 알림은 예전 기준(두 번, 2초) 그대로
    for kw, step, hold in (({}, long_miss(extra=13), False), ({"extra_jamo": 0}, long_miss(extra=30), False),
                           ({}, long_miss(extra=30, status="pending"), False), ({}, long_miss(extra=30), True)):
        other = DeviationDetector(**kw)
        other.update(move(1), 1, 0)
        assert other.update(step, 1, 1000, hold=hold) is None


def test_long_unlike_speech_in_song_does_not_wait():
    """노래 구간에서 가사와 안 비슷한 긴 말(song_long_jamo 18 자모 이상)이 두 번 이어지면 4초(song_after)를 안 기다리고 약한 알림.
    짧은 엉뚱한 가사(노래를 잘못 알아들음)는 예전처럼 4초를 기다리고, song_long_jamo=0 이면 긴 말도 4초를 기다린다.
    결과가 드물면(whisper 3초마다) 안 본다."""
    d = DeviationDetector()
    assert d.update(long_miss(size=20), 0, 0, hold=True) is None
    alert = d.update(long_miss(size=20), 0, 1000, hold=True)
    assert alert and alert.soft and alert.since == 0 and alert.return_cue_id is None
    ret = d.update(move(2, ctype="lyric"), 1, 3000, hold=True)
    assert ret and ret.soft and ret.return_cue_id == 2
    for kw, size in (({}, 10), ({"song_long_jamo": 0}, 20)):
        other = DeviationDetector(**kw)
        assert all(other.update(long_miss(size=size), 0, t, hold=True) is None for t in (0, 1000, 2000, 3000))
        late = other.update(long_miss(size=size), 0, 4000, hold=True)
        assert late and late.soft and late.since == 0
    slow = DeviationDetector()
    for k, t in enumerate((0, 3000, 6000)):
        slow.update(move(k + 1, ctype="lyric"), k, t, hold=True)
    assert slow.update(long_miss(size=20), 2, 9000, hold=True) is None
    assert slow.update(long_miss(size=20), 2, 12000, hold=True) is None   # 3초 뒤 두 번째: 아직 4초가 안 됨


def _random_steps(seed, extra_size=True, n=400):
    """시험용 결과 열: 맞음 · 머묾 · 안 맞음 · 빈 결과 · 먼 줄 후보 · 놓침. 노래 구간은 지금 줄이 가사일 때 (줄이 바뀔 때만 바뀜)."""
    import random
    rnd = random.Random(seed)
    out, idx, lyric, t = [], 1, False, 0
    for _ in range(n):
        t += rnd.choice((900, 1000, 1000, 1100, 1500))
        r = rnd.random()
        if r < 0.3:
            idx += rnd.choice((0, 1, 1, 1, 2, 3))
            lyric = rnd.random() < 0.3
            step = Step("move" if r < 0.25 else "stay", Cue(idx, idx, "lyric" if lyric else "dialogue", "", "x"), 90,
                        size=rnd.randint(6, 30) if extra_size else 0)
        elif r < 0.75:
            near = rnd.random() < 0.15
            cand = Cue(idx + 1, idx + 1, "dialogue", "", "x") if near else None
            step = Step(rnd.choice(("miss", "miss", "miss", "pending", "lost")), CUE, 75 if near else 30, cand,
                        extra=rnd.randint(0, 30) if extra_size else 0, size=rnd.randint(6, 40) if extra_size else 0)
        else:
            step = quiet()
        out.append((step, idx, t, lyric))
    return out


def _alerts(kw, steps):
    d = DeviationDetector(**kw)
    return [(t, a.deviation_type, a.since, a.return_cue_id, a.soft) for step, idx, t, lyric in steps
            if (a := d.update(step, idx, t, hold=lyric))]


def test_extra_and_long_song_rules_leave_hard_alerts_alone():
    """두 규칙(extra_jamo, song_long_jamo)은 약한 알림만 더한다: 켜도 이탈 알림(강한 알림)의 시각 · 유형 · since · 복귀 큐는
    끈 것과 같다. 글자 길이를 모르는 결과(extra · size 0, 예전 Step)는 알림 전부가 끈 것과 같다."""
    off = {"extra_jamo": 0, "song_long_jamo": 0}
    soft_more = 0
    for seed in range(20):
        steps = _random_steps(seed)
        on_alerts, off_alerts = _alerts({}, steps), _alerts(off, steps)
        assert [a for a in on_alerts if not a[4]] == [a for a in off_alerts if not a[4]]
        soft_more += len(on_alerts) - len(off_alerts)
        plain = _random_steps(seed, extra_size=False)
        assert _alerts({}, plain) == _alerts(off, plain)
    assert soft_more > 0                       # 시험 열에서 두 규칙이 실제로 약한 알림을 더했음
