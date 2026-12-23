"""평가 지표 계산 확인 (샘플 대본 + 손으로 만든 라벨 · 타임라인)."""
from eval.metrics import evaluate


def test_perfect_timeline_scores_full(sample_cues):
    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:5]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    timeline = [(t + 0.5, cid) for t, cid in labels[1:]]          # 0.5초 늦게 따라감
    rep = evaluate(timeline, labels, sample_cues, end_sec=14.5)
    assert rep.accuracy == 1.0                                   # 1칸 이내라 모두 정답
    assert rep.reach_median == 0.5 and rep.missed == 0 and rep.back == 0


def test_stuck_timeline_scores_low_and_counts_missed(sample_cues):
    lines = [c for c in sample_cues if c.type == "dialogue"][:6]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    rep = evaluate([], labels, sample_cues, end_sec=17.5)         # 화면이 첫 큐에서 안 움직임
    assert rep.accuracy < 0.5 and rep.missed == 5


def test_repeated_line_is_not_counted_missed(sample_cues):
    """배우가 앞 줄을 다시 말해 같은 큐가 라벨에 두 번 있어도, 화면이 다 따라갔으면 못 나온 큐는 없다."""
    lines = [c for c in sample_cues if c.type == "dialogue"][:4]
    order = [lines[0], lines[1], lines[2], lines[1], lines[2], lines[3]]     # 2 · 3번 줄을 한 번 더
    labels = [(i * 3.0, c.id) for i, c in enumerate(order)]
    timeline = [(t + 0.5, cid) for t, cid in labels[1:]]
    rep = evaluate(timeline, labels, sample_cues, end_sec=17.5)
    assert rep.missed == 0


def test_sound_cue_counts_as_previous_tracked_cue(sample_cues):
    by_id = {c.id: c for c in sample_cues}
    assert by_id[110].type == "sound"
    labels = [(0.0, 109), (3.0, 110)]                             # 3초부터 음향 큐 진행 중
    rep = evaluate([(0.0, 109)], labels, sample_cues, end_sec=6.0)
    assert rep.accuracy == 1.0                                   # 음향 큐 동안은 109 를 보여 주면 정답


def test_processing_order_follows_the_pipeline():
    """저장된 결과를 다시 돌릴 때 파이프라인과 같은 순서: 조각 순서, 늦게 와서 쓴 결과는 도착한 때, 버린 결과는 뺌."""
    from eval.metrics import processing_order
    recs = [{"chunk_end": 1.0, "proc_sec": 1.0},
            {"chunk_end": 2.0, "proc_sec": 2.5, "late": True, "late_used": True},   # 4.5초에 도착
            {"chunk_end": 3.0, "proc_sec": 1.0},
            {"chunk_end": 4.0, "proc_sec": 1.0},
            {"chunk_end": 4.5, "proc_sec": 9.0, "late": True}]                     # 늦어서 버림
    assert [r["chunk_end"] for r in processing_order(recs)] == [1.0, 3.0, 2.0, 4.0]
    seq = [{"chunk_end": 3.0, "proc_sec": 2.0}, {"chunk_end": 4.5, "proc_sec": 0.3}]  # 하나씩 보낸 기록은 조각 순서
    assert [r["chunk_end"] for r in processing_order(seq)] == [3.0, 4.5]


def test_exact_and_only_given_cues(sample_cues):
    """같은 큐 비율, 그리고 only 로 고른 큐를 말하는 동안만 세기 (숫자 대사만 볼 때)."""
    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:4]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    timeline = [(t + 2.0, cid) for t, cid in labels[1:]]          # 2초 늦게 따라감
    rep = evaluate(timeline, labels, sample_cues, end_sec=11.5)
    assert rep.accuracy == 1.0 and rep.exact == 0.5
    one = evaluate(timeline, labels, sample_cues, end_sec=11.5, only={lines[2].id})
    assert one.samples == 6 and one.reach == {lines[2].id: 2.0} and one.missed == 0


def test_unseen_counts_cues_jumped_over(sample_cues):
    """뒤 큐로 건너뛰어 화면에 한 번도 안 보인 큐 (missed 는 뒤 큐에 닿으면 지난 것으로 셈)."""
    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:4]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    rep = evaluate([(4.0, lines[1].id), (10.0, lines[3].id)], labels, sample_cues, end_sec=11.5)
    assert rep.unseen == 1 and rep.missed == 0


def test_screen_unseen_counts_grouped_and_passed_lines(sample_cues):
    """송출 칸 기준: 지나간 줄로 보인 줄은 본 것으로 센다. 그 무렵 말하지 않은 줄이 보이면 잘못 띄움."""
    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:4]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    timeline = [(4.0, lines[1].id), (10.0, lines[3].id)]           # lines[2] 는 화면에 안 뜸
    assert evaluate(timeline, labels, sample_cues, end_sec=11.5).screen_unseen == 1
    rep = evaluate(timeline, labels, sample_cues, end_sec=11.5, passed=[(10.0, [lines[2].id])])
    assert rep.unseen == 1 and rep.screen_unseen == 0 and rep.wrong_passed == 0
    early = evaluate(timeline, labels, sample_cues, end_sec=11.5, passed=[(4.0, [lines[2].id])])   # 말하기 전에 띄움
    assert early.wrong_passed == 1


def test_unsure_flag_accuracy(sample_cues):
    """신뢰도를 주면 '불확실'(0.6 미만)일 때와 아닐 때 ±1큐 정확도를 따로 잰다."""
    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:4]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    rep = evaluate([(9.5, lines[3].id)], labels, sample_cues, end_sec=11.5,
                   conf=[(0.0, 1.0), (6.0, 0.5), (9.5, 1.0)])     # 6 ~ 9.5초: 화면이 첫 줄에 뒤처져 있고 '불확실'
    assert rep.unsure_acc == 0.0 and rep.sure_acc == 1.0 and abs(rep.unsure - 7 / 24) < 1e-9


def test_short_followers_match_the_screen():
    """곧 나올 짧은 줄 (ui/src/shortLines.ts 와 같음): 음향 줄은 건너뛰고, 5음절 이하 대사를 2줄까지."""
    from engine.cue_loader import parse_cues
    from eval.metrics import short_followers

    cues = parse_cues("id,order,type,speaker,text\n1,1,dialogue,가,오늘은 비가 정말 많이 오네요\n2,2,dialogue,나,그러게\n"
                      "3,3,sound,,(천둥)\n4,4,dialogue,가,응\n5,5,dialogue,나,짧다\n")
    assert short_followers(cues, 1) == [2, 4] and short_followers(cues, 5) == []


def test_suite_table(tmp_path, sample_cues):
    """세트 파일 하나로 묶음마다 위치 추적 · 이탈 감지 값을 모아 표를 만든다."""
    import json
    import shutil

    from conftest import SAMPLE_CSV
    from eval import suite

    lines = [c for c in sample_cues if c.type in ("dialogue", "lyric")][:4]
    shutil.copy(SAMPLE_CSV, tmp_path / "cues.csv")
    (tmp_path / "labels.txt").write_text("".join(f"{i * 3.0}\t{i * 3.0}\t{c.id}\n" for i, c in enumerate(lines)),
                                         encoding="utf-8")
    with open(tmp_path / "run.jsonl", "w", encoding="utf-8") as f:
        for i, c in enumerate(lines):
            f.write(json.dumps({"chunk_start": i * 3.0, "chunk_end": i * 3.0 + 3.0, "text": c.text, "proc_sec": 0.0},
                               ensure_ascii=False) + "\n")
    (tmp_path / "truth.json").write_text(json.dumps({"labels": "labels.txt", "deviations": [
        {"id": "X", "type": "skip", "return_cue_id": lines[3].id, "start_sec": 100.0, "end_sec": 100.0}]}),
        encoding="utf-8")
    (tmp_path / "set.json").write_text(json.dumps({"groups": [
        {"name": "정상", "cues": "cues.csv", "labels": "labels.txt", "runs": [{"results": "run.jsonl"}]},
        {"name": "정답 있음", "cues": "cues.csv", "runs": [{"results": "run.jsonl", "truth": "truth.json"}]},
    ]}, ensure_ascii=False), encoding="utf-8")
    plain, with_truth = suite.run(tmp_path / "set.json")
    assert plain["accuracy"] == 1.0 and plain["missed"] == plain["unseen"] == 0 and plain["false"] == 0 and plain["deviations"] == 0
    assert plain["screen_unseen"] == plain["wrong_passed"] == 0
    assert with_truth["deviations"] == 1 and with_truth["found"] == 0 and with_truth["accuracy"] == 1.0
    table = suite.markdown([plain, with_truth])
    assert "| 정상 | 1 |" in table and "0/1" in table


def test_script_deletion_variants(sample_cues):
    """대본 삭제 시험: 지울 대사는 대사만, 한 벌 안에서 gap 초 넘게 떨어지고, 정답 이탈은 지운 줄 ~ 다음 남은 줄."""
    from eval.script_deletion import make_variants
    labels = [(i * 3.0, c.id) for i, c in enumerate(sample_cues)]
    start = {cid: t for t, cid in labels}
    kinds = {c.id: c.type for c in sample_cues}
    variants = make_variants(sample_cues, labels, gap=10.0, min_sec=1.5)
    assert variants
    seen = set()
    for deleted, truth in variants:
        times = sorted(d["start_sec"] for d in truth)
        assert all(b - a >= 10.0 for a, b in zip(times, times[1:]))
        for d in truth:
            cid = int(d["id"][1:])
            assert cid in deleted and kinds[cid] == "dialogue" and d["type"] == "adlib"
            assert d["end_sec"] == start[d["return_cue_id"]] > d["start_sec"]
            assert kinds[d["return_cue_id"]] in ("dialogue", "lyric")
        assert not deleted & seen          # 한 대사는 한 벌에서만 지움
        seen |= deleted


def test_script_insertion_variants(sample_cues):
    """대본 끼워 넣기 시험: A, B 사이에 다른 대본의 긴 대사를 끼우고, 정답은 A 시작 ~ B 시작, 복귀 큐 B, 유형 누락."""
    from dataclasses import replace
    from eval.script_insertion import make_variants
    labels = [(i * 3.0, c.id) for i, c in enumerate(sample_cues)]
    start = {cid: t for t, cid in labels}
    pool = [replace(c, id=900 + k) for k, c in enumerate(sample_cues) if c.type == "dialogue"]
    variants = make_variants(sample_cues, labels, lines=2, gap=5.0, pool=pool, min_len=1)
    assert variants
    orig = {c.id for c in sample_cues}
    for new, truth in variants:
        ids = [c.id for c in new]
        assert len(set(ids)) == len(ids) and orig <= set(ids)
        assert [c.order for c in new] == list(range(1, len(new) + 1))
        for d in truth:
            a = int(d["id"][1:].split("+")[0])
            k = ids.index(a)
            assert all(i not in orig for i in ids[k + 1:k + 3])      # A 바로 뒤에 끼운 줄 2개
            nxt = next(c.id for c in new[k + 3:] if c.type in ("dialogue", "lyric") and c.jamo)
            assert nxt == d["return_cue_id"]                         # 그다음 추적하는 줄이 B
            assert d["type"] == "skip" and d["start_sec"] == start[a] and d["end_sec"] == start[d["return_cue_id"]]


def test_record_repeat_variants(sample_cues):
    """녹음 되풀이 시험: A ~ B 앞 구간 기록을 B 시작 자리에 한 번 더 넣고 뒤 기록을 그만큼 미룬다. 정답은 반복, 복귀 큐 A."""
    from eval.record_repeat import make_variants
    lines = [c for c in sample_cues if c.type == "dialogue" and c.jamo]
    labels = [(i * 3.0, c.id) for i, c in enumerate(lines)]
    records = [{"chunk_start": i * 3.0, "chunk_end": i * 3.0 + 2.5, "text": c.text} for i, c in enumerate(lines)]
    variants = make_variants(sample_cues, labels, records, lines=1, gap=5.0)
    assert variants
    for recs, truth in variants:
        assert len(recs) == len(records) + len(truth)       # 1줄 되풀이 = 줄마다 기록 하나 더
        first = min(truth, key=lambda d: d["start_sec"])
        assert first["type"] == "repeat" and first["end_sec"] - first["start_sec"] == 3.0
        a = first["return_cue_id"]
        again = [r for r in recs if r["text"] == next(c.text for c in sample_cues if c.id == a)]
        assert [r["chunk_start"] for r in again][1] == first["start_sec"]   # A 를 B 시작 자리에서 다시 말함


def test_script_deletion_two_lines(sample_cues):
    """이어진 대사 2줄 지움: 정답은 첫 지운 줄 시작 ~ 다음 남은 줄 시작, 노래 옆은 지운 묶음 앞뒤 줄로 판단."""
    from eval.script_deletion import make_variants
    labels = [(i * 3.0, c.id) for i, c in enumerate(sample_cues)]
    start = {cid: t for t, cid in labels}
    ids = [c.id for c in sample_cues]
    kinds = {c.id: c.type for c in sample_cues}
    tracked = [c.id for c in sample_cues if c.type in ("dialogue", "lyric") and c.jamo]
    variants = make_variants(sample_cues, labels, gap=5.0, min_sec=1.0, lines=2)
    assert variants
    rows = [d for _, truth in variants for d in truth]
    for deleted, truth in variants:
        for d in truth:
            a, b = d["deleted"]
            assert {a, b} <= deleted and kinds[a] == kinds[b] == "dialogue"
            assert tracked.index(b) == tracked.index(a) + 1                 # 이어진 두 줄
            assert d["return_cue_id"] == tracked[tracked.index(b) + 1]       # 그다음 추적하는 줄로 복귀
            assert d["start_sec"] == start[a] and d["end_sec"] == start[d["return_cue_id"]]
            near = [ids[k] for k in (ids.index(a) - 1, ids.index(b) + 1) if 0 <= k < len(ids)]
            assert d["song"] == any(kinds[x] == "lyric" for x in near)
    assert any(d["song"] for d in rows) and not all(d["song"] for d in rows)


def test_events_hard_alert_and_before_end(sample_cues):
    """since 가 같은 알림 묶음에서 강한 알림(soft 아닌 것, 복귀 알림 포함)이 처음 온 시각과, 정답 끝 전에 찾았는지."""
    from engine.deviation import Alert
    from eval.deviation_eval import events_of, score
    alerts = [(1.0, Alert("adlib", 500, None, soft=True)), (3.0, Alert("adlib", 500, None)), (5.0, Alert("adlib", 500, 107, soft=True)),
              (21.0, Alert("adlib", 20000, None, soft=True)), (26.0, Alert("adlib", 20000, 109)),
              (41.0, Alert("adlib", 40000, None, soft=True))]
    ev = events_of(alerts)
    assert [e["t_hard"] for e in ev] == [3.0, 26.0, None]
    assert [e["soft"] for e in ev] == [False, False, True] and ev[0]["since"] == 0.5
    truth = [{"type": "adlib", "start_sec": 0.0, "end_sec": 4.0, "return_cue_id": 107},
             {"type": "adlib", "start_sec": 19.0, "end_sec": 20.0, "return_cue_id": 109},
             {"type": "adlib", "start_sec": 39.0, "end_sec": 45.0, "return_cue_id": 111}]
    rows = score(alerts, truth, sample_cues)["rows"]
    assert all(r["found"] for r in rows)
    assert [r["hard"] for r in rows] == [True, True, False] and rows[0]["hard_delay"] == 3.0
    assert [r["before_end"] for r in rows] == [True, False, True]
    assert rows[0]["since_err"] == 0.5 and rows[0]["ret_time"] == 1.0


def test_script_deletion_written_and_caught(sample_cues):
    """지운 줄이 인식 글자로 적힌 비율 (정답 구간과 겹치는 조각)과 '인식된 말' 칸에 담긴 비율 (since ~ 복귀 알림에 받은 조각)."""
    from engine.deviation import Alert
    from eval.script_deletion import rate
    lines = {c.id: c for c in sample_cues}
    gone = [105, 106]
    records = [{"chunk_start": 0.0, "chunk_end": 2.5, "text": lines[105].text, "proc_sec": 1.0},
               {"chunk_start": 2.5, "chunk_end": 5.0, "text": lines[106].text, "proc_sec": 1.0},
               {"chunk_start": 5.0, "chunk_end": 7.5, "text": lines[107].text, "proc_sec": 1.0},
               {"chunk_start": 30.0, "chunk_end": 32.5, "text": "전혀 상관없는 말을 길게 합니다", "proc_sec": 1.0}]
    truth = [{"id": "#105", "type": "adlib", "start_sec": 0.0, "end_sec": 5.5, "return_cue_id": 107, "deleted": gone},
             {"id": "#112", "type": "adlib", "start_sec": 30.0, "end_sec": 33.0, "return_cue_id": 113, "deleted": [112]}]
    alerts = [(2.0, Alert("adlib", 1000, None)), (7.0, Alert("adlib", 1000, 107))]
    jamo = lambda d: "".join(lines[x].jamo for x in d["deleted"])  # noqa: E731
    first, second = rate(alerts, truth, sample_cues, records, jamo)["rows"]
    assert first["found"] and first["before_end"] and first["hard"]
    assert first["written"] == 1.0
    assert first["caught"] == 1.0          # 1 ~ 7초에 받은 조각 (3.5초, 6초) 에 두 줄이 다 있음
    assert not second["found"] and second["written"] < 0.3 and second["caught"] is None


def test_replay_leads_the_screen_line_like_the_pipeline(sample_cues):
    """lead_pace 를 켜고 저장 기록을 다시 돌리면 결과 사이 1초마다 화면 줄을 앞당긴 것도 타임라인에 들어간다."""
    from eval.run_eval import replay
    lines = [c for c in sample_cues if c.type == "dialogue"]
    recs = [{"chunk_start": 0.0, "chunk_end": 3.0, "text": lines[0].text, "proc_sec": 0.5},
            {"chunk_start": 9.0, "chunk_end": 12.0, "text": lines[1].text, "proc_sec": 0.5}]
    assert replay(sample_cues, recs, {})[-1] == (12.5, lines[1].id)
    conf = []
    t, cue = replay(sample_cues, recs, {"lead_pace": 1}, conf=conf)[-1]
    assert 3.5 < t < 12 and cue == lines[1].id and dict(conf)[t] < 0.6 <= conf[-1][1]
