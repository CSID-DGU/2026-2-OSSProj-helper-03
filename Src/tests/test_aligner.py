from engine.aligner import Aligner


def dialogue(cues):
    return [c for c in cues if c.type == "dialogue"]


def test_follows_script_in_order(sample_cues):
    al = Aligner(sample_cues)
    for c in dialogue(sample_cues)[:6]:
        step = al.update(c.text)
        assert step.matched and al.current.id == c.id


def test_short_text_is_skipped(sample_cues):
    al = Aligner(sample_cues)
    step = al.update("네")
    assert step.status == "skip" and not step.heard


def test_far_jump_needs_confirmation(sample_cues):
    al = Aligner(sample_cues, strong=101, far=0)   # 긴 문장 즉시 이동 · 먼 이동 근거는 끄고 확인 규칙만 본다
    lines = dialogue(sample_cues)
    target = lines[8]
    first = al.update(target.text)
    assert first.status == "pending" and al.current.id != target.id
    second = al.update(target.text)
    assert second.status == "move" and al.current.id == target.id


def test_off_script_speech_is_a_miss(sample_cues):
    al = Aligner(sample_cues)
    al.update(dialogue(sample_cues)[0].text)
    step = al.update("아 오늘 비 진짜 많이 오네 여러분 우산 챙기셨어요")
    assert step.heard and not step.matched


def test_jump_to_and_hints(sample_cues):
    al = Aligner(sample_cues)
    target = dialogue(sample_cues)[5]
    assert al.jump_to(target.id)
    lines = dialogue(sample_cues)
    hints = al.hint_cues(3)
    # 현재 + 다음 3줄, 그다음 지나간 2줄 (가까운 것부터)
    assert [c.id for c in hints] == [c.id for c in lines[5:9]] + [lines[4].id, lines[3].id]
    assert [c.id for c in Aligner(sample_cues, hint_back=0, start_id=target.id).hint_cues(3)] == [c.id for c in lines[5:9]]


def test_text_spanning_cues_moves_to_the_later_one(sample_cues):
    """한 조각에 대사 두 줄이 들어 있으면 뒤쪽(방금 말한) 큐로 간다 (anchor=end)."""
    al = Aligner(sample_cues)
    lines = dialogue(sample_cues)
    step = al.update(lines[0].text + " " + lines[1].text)
    assert step.matched and al.current.id == lines[1].id


def test_fast_exchange_moves_several_cues_at_once(sample_cues):
    """짧은 대사가 빠르게 오가 한 번에 3~4큐를 지나가도 확인 없이 바로 따라간다 (small_step=4)."""
    al = Aligner(sample_cues, strong=101)
    lines = dialogue(sample_cues)
    al.update(lines[0].text)
    step = al.update(lines[3].text)
    assert step.status == "move" and al.current.id == lines[3].id


def test_lost_prefers_nearest_repeat():
    """같은 대사가 대본에 두 번 있으면, 놓친 상태에서도 가까운 쪽으로 간다 (near_first)."""
    from engine.cue_loader import parse_cues
    rows = ["id,order,type,speaker,text"]
    words = ["처음 인사를 드립니다", "오늘은 날씨가 맑네요", "자 이제 해봅시다", "점심은 무엇을 먹을까",
             "저녁에는 비가 온대요", "우산을 챙겨야겠네요", "버스가 곧 도착합니다", "다음 역에서 내려요",
             "자 이제 해봅시다", "모두 수고하셨습니다"]
    rows += [f"{i},{i},dialogue,가,{w}" for i, w in enumerate(words, 1)]
    cues = parse_cues("\n".join(rows) + "\n")
    al = Aligner(cues, ahead=3)
    al.update("오늘은 날씨가 맑네요")
    for _ in range(3):                                 # 대본에 없는 말로 놓친 상태 만들기
        al.update("전혀 상관없는 이야기를 길게 합니다")
    assert al.lost
    al.update("자 이제 해봅시다")
    assert al.current.id == 3                          # 9번이 아니라 가까운 3번


def test_jump_over_unheard_lines_reports_skipped(sample_cues):
    """배우가 대사 두 줄을 건너뛰면, 지나친 두 줄이 Step.skipped 에 들어간다 (누락 근거)."""
    al = Aligner(sample_cues)
    lines = dialogue(sample_cues)
    al.update(lines[0].text)
    al.update(lines[1].text)
    step = al.update(lines[4].text)
    assert step.matched and al.current.id == lines[4].id
    assert [c.id for c in step.skipped] == [lines[2].id, lines[3].id]


def test_passing_heard_lines_is_not_a_skip(sample_cues):
    """한 조각에 여러 줄이 들어 있어 한 번에 지나가도, 들은 줄은 skipped 가 아니다."""
    al = Aligner(sample_cues)
    lines = dialogue(sample_cues)
    al.update(lines[0].text)
    step = al.update(" ".join(c.text for c in lines[1:4]))
    assert al.current.id == lines[3].id and step.skipped == ()
    assert [c.id for c in step.passed] == [lines[1].id, lines[2].id]   # 화면에 안 뜨고 지나간 줄 (지나간 줄 함께 띄우기)


def test_passed_lines_leave_out_skipped_ones(sample_cues):
    """지나간 줄로는 누락 근거가 없는 줄만 알린다. 안 들린 줄을 지나치면 그 줄은 빠진다."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues)
    al.update(lines[0].text)
    al.update(lines[1].text)
    assert al.update(lines[4].text).passed == ()                    # 두 줄 다 안 들림 (누락)
    al = Aligner(sample_cues)
    al.update(lines[0].text)
    step = al.update(lines[2].text + " " + lines[3].text)
    assert [c.id for c in step.skipped] == [lines[1].id] and [c.id for c in step.passed] == [lines[2].id]


def test_confidence_drops_when_position_is_doubtful(sample_cues):
    """화면 줄을 믿을 만한 정도: 약하게 맞아서 옮겼거나 큰 이동 후보가 기다리면 0.5 (화면 '불확실'), 오퍼레이터가 맞추면 1."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues)
    al.update(lines[0].text)
    assert al.confidence == 1.0
    al.update("그래두 문 열어 누가 올지 몰라")                      # 다음 줄과 약하게 맞음 (점수 80 미만)
    assert al.current.id == lines[1].id and al.confidence == 0.5
    al.update(lines[1].text)                                      # 같은 줄을 제대로 들음
    assert al.confidence == 1.0
    al.update(lines[8].text)                                      # 먼 줄 한 번: 큰 이동 후보만 생김
    assert al.current.id == lines[1].id and al.confidence == 0.5
    al.jump_to(lines[2].id)
    assert al.confidence == 1.0


def test_unsaid_line_sharing_words_is_not_passed():
    """말하지 않은 대사가 다음 줄과 낱말 몇 개만 같으면(부분 일치 점수는 넘어서 누락으로는 안 셈) 지나간 줄로도 안 알린다."""
    from engine.cue_loader import parse_cues

    cues = parse_cues("id,order,type,speaker,text\n1,1,dialogue,가,오늘 아침에 우산을 챙겨 왔어요\n"
                      "2,2,dialogue,나,신발장에 뭐가 있더라\n3,3,dialogue,가,현관 옆 신발장에 걸어 뒀어\n"
                      "4,4,dialogue,나,고마워 이제 나가자\n")
    al = Aligner(cues)
    al.update(cues[0].text)
    step = al.update(cues[2].text)
    assert al.current.id == 3 and step.skipped == () and step.passed == ()


def test_going_back_to_a_heard_line_is_again(sample_cues):
    al = Aligner(sample_cues)
    lines = dialogue(sample_cues)
    for c in lines[:5]:
        al.update(c.text)
    al.update(lines[2].text)
    step = al.update(lines[2].text)               # 뒤로 가는 이동은 두 번 확인
    assert step.matched and al.current.id == lines[2].id and step.again


def test_step_head_is_where_the_match_starts_in_the_line(sample_cues):
    """Step.head: 줄을 처음부터 말했으면 0, 줄 중간부터 말했으면 그만큼 뒤 (이탈 감지기가 반복과 추적기 보정을 가름)."""
    al = Aligner(sample_cues)
    lines = dialogue(sample_cues)
    assert al.update(lines[0].text).head == 0
    text = lines[1].text
    step = al.update(text[len(text) // 2:])
    assert step.matched and al.current.id == lines[1].id and step.head > 6
    step = al.update(lines[2].text)
    assert step.matched and al.current.id == lines[2].id and step.head == 0


def _scene_cues(with_scene: bool):
    from engine.cue_loader import parse_cues
    words = ["처음 인사를 드립니다", "오늘은 날씨가 맑네요", "점심은 무엇을 먹을까", "저녁에는 비가 온대요",
             "우산을 챙겨야겠네요", "버스가 곧 도착합니다", "다음 역에서 내려요", "모두 수고하셨습니다",
             "창문을 조금 열어 둘까", "커피를 한 잔 더 주세요", "내일 아침에 다시 만나요", "기차표를 미리 사 두었어"]
    if with_scene:   # 장면 셋: 1-1 (1~4), 1-2 (5~8), 2-1 (9~12)
        rows = ["cue_id,act,scene,type,speaker,text_ko"]
        rows += [f"{i},{1 if i <= 8 else 2},{1 if i <= 4 or i > 8 else 2},대사,가,{w}" for i, w in enumerate(words, 1)]
    else:
        rows = ["id,order,type,speaker,text"] + [f"{i},{i},dialogue,가,{w}" for i, w in enumerate(words, 1)]
    return parse_cues("\n".join(rows) + "\n")


def lose(al):
    al.update("오늘은 날씨가 맑네요")
    for _ in range(3):
        al.update("전혀 상관없는 이야기를 길게 합니다")
    assert al.lost


def test_lost_search_stays_in_scene_and_next_scene():
    cues = _scene_cues(True)
    assert cues[0].scene == "1-1" and cues[8].scene == "2-1"
    al = Aligner(cues, ahead=1, far=0)                 # 먼 이동 근거는 따로 시험
    lose(al)
    al.update("내일 아침에 다시 만나요")              # 2막 1장 (현재 장면 + 다음 장면 밖) → 못 감
    assert al.current.id == 2
    al.update("다음 역에서 내려요")                   # 다음 장면(1막 2장)은 찾는다
    al.update("다음 역에서 내려요")
    assert al.current.id == 7


def test_lost_search_window_without_scene_info():
    cues = _scene_cues(False)
    assert cues[0].scene == ""
    al = Aligner(cues, ahead=1, lost_window=4)
    lose(al)
    al.update("내일 아침에 다시 만나요")              # 11번: 4큐 창 밖
    assert al.current.id == 2
    al = Aligner(cues, ahead=1, lost_window=0, pace=0, far=0)   # 0 = 끝까지 (개선 전). 빠르기 · 먼 이동 확인은 따로 시험
    lose(al)
    al.update("내일 아침에 다시 만나요")
    al.update("내일 아침에 다시 만나요")
    assert al.current.id == 11


def test_stale_candidate_does_not_confirm_a_far_jump(sample_cues):
    """한참 전에 한 번 나온 큰 이동 후보는 버린다 (예전에는 1분 뒤 엉뚱한 말 한 번으로 10큐 넘게 튐)."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues, strong=101, pace=0, far=0)
    al.update(lines[0].text, 3)
    assert al.update(lines[8].text, 6).status == "pending"
    for t in range(9, 33, 3):                          # 대본과 상관없는 말이 이어짐
        al.update("전혀 상관없는 이야기를 길게 합니다", t)
    step = al.update(lines[8].text, 33)                # 27초 뒤 다시: 새 후보로만 셈
    assert step.status == "pending" and al.current.id == lines[0].id
    al = Aligner(sample_cues, strong=101, pace=0, pending_sec=0, far=0)   # 개선 전: 오래된 후보로 이동
    al.update(lines[0].text, 3)
    al.update(lines[8].text, 6)
    for t in range(9, 33, 3):
        al.update("전혀 상관없는 이야기를 길게 합니다", t)
    assert al.update(lines[8].text, 33).status == "move"


def test_too_fast_jump_needs_one_more_confirmation(sample_cues):
    """지나칠 대사를 사람이 말할 수 없는 빠르기로 건너뛰면 긴 문장이라도 바로 안 가고, 확인을 한 번 더 받는다.
    오래 뒤처졌다가 따라잡는 이동(지나친 대사를 말할 시간이 있었음)은 그대로."""
    lines = dialogue(sample_cues)
    target = lines[10]
    al = Aligner(sample_cues, far=0)                   # 먼 이동 확인은 따로 시험
    al.update(lines[0].text, 3)
    assert al._too_fast(al.items.index(target))
    assert al.update(target.text, 4.5).status == "pending"        # 긴 문장 100점이어도 바로 안 감
    assert al.update(target.text, 6).status == "pending"          # 두 번으로는 부족
    assert al.update(target.text, 7.5).status == "move"
    al = Aligner(sample_cues, far=0)
    al.update(lines[0].text, 3)
    for t in range(6, 120, 3):                         # 2분 가까이 못 따라감 (지나친 대사를 말할 시간 충분)
        al.update("", t)
    assert not al._too_fast(al.items.index(target))
    assert al.update(target.text, 120).status == "move"           # 긴 문장이 확실히 맞으면 바로


def _chunks(*parts: str):
    """겹친 조각처럼: 같은 말이 앞뒤 조각에 두 번씩 들어간다."""
    out = []
    for p in parts:
        out += [p, p]
    return out


def test_one_line_adlib_matching_a_far_line_does_not_jump(sample_cues):
    """애드리브 한마디가 20큐 뒤 짧은 대사(#127 "무슨 말인데요?")와 똑같아도 그리로 튀지 않는다.
    배우가 대본으로 돌아오면(#109) 그대로 따라간다. (예전: 겹친 조각에 두 번 들어가 확인 두 번 → 20큐 건너뜀)"""
    byid = {c.id: c for c in sample_cues}
    al = Aligner(sample_cues, start_id=108)
    t = 0.0
    for text in _chunks(byid[127].text, byid[127].text, "그러니까 내 말은", byid[127].text):
        t += 1.5
        step = al.update(text, t)
        assert al.current.id == 108, (text, step)
    assert al.update(byid[109].text, t + 1.5).matched and al.current.id == 109
    old = Aligner(sample_cues, start_id=108, far=0)                # 예전: 놓침 3번 뒤 확인 두 번으로 20큐를 건너뜀
    for i, text in enumerate(_chunks(byid[127].text, byid[127].text, byid[127].text)):
        old.update(text, 1.5 * (i + 1))
    assert old.current.id == 127


def test_far_lines_heard_right_away_wait_for_the_operator(sample_cues):
    """말소리를 계속 듣고 있었는데 20큐 뒤 대사(#127 → #128)가 이어서 나오면, 애드리브인지 정말 건너뛴 것인지 모르므로
    따라가지 않고 그 자리에 머문다 (이탈 알림이 뜨고, 정말 건너뛰었으면 오퍼레이터가 위치를 맞춤)."""
    byid = {c.id: c for c in sample_cues}
    al = Aligner(sample_cues, start_id=108)
    t = 0.0
    for text in _chunks(byid[127].text, byid[127].text + " " + byid[128].text, byid[128].text):
        t += 1.5
        al.update(text, t)
        assert al.current.id == 108
    assert al.jump_to(128) and al.update(byid[128].text, t + 1.5).matched and al.current.id == 128
    old = Aligner(sample_cues, start_id=108, far=0)                # 예전: 그대로 따라감
    for i, text in enumerate(_chunks(byid[127].text, byid[127].text + " " + byid[128].text, byid[128].text)):
        old.update(text, 1.5 * (i + 1))
    assert old.current.id == 128


def test_far_skip_is_followed_after_three_lines(sample_cues):
    """먼 곳의 서로 다른 대사를 세 줄 넘게 이어서 들으면 배우가 정말 거기서 대본을 이어 가는 것이므로 따라간다
    (노래 · 인식 끊김으로 뒤처졌다 따라잡는 경우). 한두 줄로는 머문다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    start = lines[1]
    far = [c for c in lines if c.order > start.order + 6][:4]
    al = Aligner(sample_cues, start_id=start.id)
    t = 0.0
    for c in far[:2]:
        for _ in range(2):
            t += 1.5
            al.update(c.text, t)
    assert al.current.id == start.id
    for c in far[2:]:
        for _ in range(2):
            t += 1.5
            al.update(c.text, t)
    assert al.current.id in (far[2].id, far[3].id)


def _long_line_cues():
    from engine.cue_loader import parse_cues
    words = ["처음 인사를 드립니다", "오늘은 날씨가 맑네요", "점심은 무엇을 먹을까", "저녁에는 비가 온대요",
             "우산을 챙겨야겠네요", "버스가 곧 도착합니다", "다음 역에서 내려요", "모두 수고하셨습니다",
             "오늘 밤에는 바람이 아주 많이 불고 비도 내린다고 들었어요", "커피를 한 잔 더 주세요"]
    rows = ["id,order,type,speaker,text"] + [f"{i},{i},dialogue,가,{w}" for i, w in enumerate(words, 1)]
    return words, parse_cues("\n".join(rows) + "\n")


def test_catches_up_after_recognition_gap():
    """인식 글자가 한동안 없었으면(인터넷 · 마이크 끊김) 배우는 그사이 대본을 이어 갔으므로, 멀리 있는 대사를
    충분히(약 16음절 넘게) 들으면 따라잡는다. 끊김 없이 바로 같은 말이 나오면 머문다."""
    words, cues = _long_line_cues()
    al = Aligner(cues)
    al.update(words[0], 1.5)
    for t in (3.0, 4.5, 6.0, 7.5, 9.0, 10.5, 12.0):       # 10초 넘게 인식 글자 없음 (그동안 2~8번 대사)
        al.update("", t)
    al.update(words[8], 13.5)
    al.update(words[8], 15.0)
    assert al.current.id == 9
    al = Aligner(cues)
    al.update(words[0], 1.5)
    for t in (3.0, 4.5, 6.0):
        al.update(words[8], t)
    assert al.current.id == 1


def test_pending_window_follows_result_interval():
    """큰 이동 근거를 보는 시간: 결과가 1초마다(chirp) 오면 pending_sec(9초) 그대로, 3초마다(whisper)면 결과 6개 분량(18초)."""
    _, cues = _long_line_cues()
    for step, window in ((1.0, 9.0), (1.5, 9.0), (3.0, 18.0)):
        al = Aligner(cues)
        assert al.pending_window == 9.0            # 결과가 모이기 전에는 그대로
        for k in range(1, 6):
            al.update("", k * step)
        assert al.pending_window == window, step
    al = Aligner(cues, pending_results=0)
    for k in range(1, 6):
        al.update("", k * 3.0)
    assert al.pending_window == 9.0


def test_whisper_like_results_catch_up_after_losing_place():
    """3초마다 결과가 오는 엔진(whisper)이 애드리브 뒤 위치를 잃었다가 먼 대사를 제대로 알아들으면 따라잡는다.
    사이사이 엉뚱한 결과가 끼면 9초 안에는 근처 대사를 두 줄밖에 못 들어서, 예전에는 끝까지 머물렀다 (2차 이탈 237초 ~ 끝)."""
    words, cues = _long_line_cues()
    noise = "가나다라마바사 아자차카타파하"

    def run(**kw):
        al = Aligner(cues, **kw)
        al.update(words[0], 3.0)
        for t, said in ((6.0, noise), (9.0, noise), (12.0, words[5]), (15.0, noise), (18.0, words[6]),
                        (21.0, noise), (24.0, words[7])):
            al.update(said, t)
        return al.current.id

    assert run() == 8
    assert run(pending_results=0) == 1


def test_parse_settings():
    from engine.aligner import parse_settings
    assert parse_settings("") == {}
    assert parse_settings("ahead=10, lost_window=20,pace=6.5,anchor=mid") ==         {"ahead": 10, "lost_window": 20, "pace": 6.5, "anchor": "mid"}
    import pytest
    with pytest.raises(ValueError):
        parse_settings("ahaed=10")


def test_line_end_with_extra_words_stays_on_the_line():
    """줄 끝을 말할 때 인식 글자에 대본에 없는 글자가 섞여도("따라" → "따라서", 끝에 애드리브 첫마디) 다음 줄로 미리 넘어가지 않는다."""
    from engine.cue_loader import parse_cues
    lines = ["안녕하세요.", "저희는 공연 자막을 돕는 팀입니다.", "우선은 이 왼쪽에 자막을 따라 자막을 띄우는 것 까지 했습니다.",
             "다시 대본으로 돌아오면 이렇게 복귀 지점을 표시해 줍니다."]
    rows = ["id,order,type,speaker,text"] + [f"{i},{i},dialogue,가,{w}" for i, w in enumerate(lines, 1)]
    cues = parse_cues("\n".join(rows) + "\n")
    for said in ("자막을 따라서 자막을 띄우는 것까지 했습니다.", "자막을 띄우는 것까지 했습니다. 중간에 애들"):
        al = Aligner(cues, start_id=3)
        al.update(said)
        assert al.current.id == 3, said
    old = Aligner(cues, start_id=3, anchor="end")      # 예전: 맞은 구간 끝이 다음 줄 첫 글자로 넘쳐 미리 넘어감
    old.update("자막을 따라서 자막을 띄우는 것까지 했습니다.")
    assert old.current.id == 4


# 8차: 힌트 베끼기 · 인식 끊김 (실제 파이프라인처럼 조각 시작 · 끝 시각을 넘김)

def test_hint_dump_in_reverse_order_is_ignored(sample_cues):
    """지금 줄과 지나간 줄이 원문 그대로 거꾸로 이어 붙은 결과는 힌트를 통째로 베낀 것: 들은 말로 쓰지 않는다 (echo_filter)."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues, start_id=lines[5].id)
    step = al.update(lines[5].text + " " + lines[4].text, 3.0, 0.0)
    assert step.status == "skip" and al.current.id == lines[5].id
    off = Aligner(sample_cues, start_id=lines[5].id, echo_filter=0)
    assert off.update(lines[5].text + " " + lines[4].text, 3.0, 0.0).matched


def test_upcoming_hint_lines_are_stripped_from_a_real_repeat(sample_cues):
    """다음 대사 힌트 원문이 진짜 말(지나간 줄)과 섞여 나오면 다음 대사만 지운다: 지나간 줄로 돌아갈 후보가 남는다."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues, start_id=lines[5].id)
    step = al.update(lines[7].text + " " + lines[8].text + " " + lines[3].text, 3.0, 0.0)
    assert step.cand.id == lines[3].id and al.current.id == lines[5].id


def test_new_line_missing_from_the_next_chunk_counts_as_skipped(sample_cues):
    """새 줄로 넘어간 근거가 조각 끝 한 번뿐이고 소리가 겹치는 다음 조각에 그 줄이 없으면, 힌트 베끼기로 보고 안 들린 줄로 센다
    (end_check, 누락 A1: 잘린 줄을 힌트에서 베껴 적어 안 들린 줄이 하나로 세어지던 것)."""
    lines = dialogue(sample_cues)

    def run(**kw):
        al = Aligner(sample_cues, **kw)
        al.update(lines[0].text, 3.0, 0.5)
        al.update(lines[0].text + " " + lines[1].text, 8.0, 5.5)   # 1번은 베낀 글자
        return al.update(lines[3].text, 9.0, 6.5)                   # 겹치는 다음 조각: 1번이 없음

    assert [c.id for c in run().skipped] == [lines[1].id, lines[2].id]
    assert [c.id for c in run(end_check=0).skipped] == [lines[2].id]


def test_recognition_dropout_while_loud_is_not_a_skip(sample_cues):
    """소리가 컸는데 빈 결과가 이어진 동안 지나친 줄은 누락으로 세지 않는다 (dropout_guard). 조용했으면(배우가 쉼) 누락."""
    lines = dialogue(sample_cues)

    def run(loud):
        al = Aligner(sample_cues)
        al.update(lines[0].text, 3.0, 0.0)
        for k in range(4):                                          # 빈 결과 4번 (4초)
            al.update("", 4.0 + k, 1.0 + k, loud=loud)
        return al.update(lines[3].text, 8.0, 5.0)

    assert run(loud=True).skipped == ()
    assert [c.id for c in run(loud=False).skipped] == [lines[1].id, lines[2].id]


def test_restarting_a_long_line_after_a_back_candidate_is_again(sample_cues):
    """앞 줄로 돌아갈 후보가 나온 뒤, 끝까지 들었던 긴 줄을 소리가 안 겹치는 조각에서 처음부터 다시 하면 반복 (repeat_confirm, A4).
    돌아갈 후보가 없으면 같은 줄을 다시 들어도 반복으로 보지 않는다 (지금 줄 힌트 베끼기일 수 있음)."""
    lines = dialogue(sample_cues)
    head = lines[1].text.split(".")[0]                              # '그래도 문은 열어 두자' (긴 줄의 앞부분)

    def run(back):
        al = Aligner(sample_cues)
        al.update(lines[0].text, 3.0, 0.0)
        al.update(lines[1].text, 6.0, 3.0)
        if back:
            al.update(lines[0].text, 9.0, 6.0)                      # 앞 줄로 돌아갈 후보
        return al, al.update(head, 12.0, 9.0)

    al, step = run(back=True)
    assert step.status == "stay" and step.again and al.current.id == lines[1].id
    assert not run(back=False)[1].again


def test_crossing_into_the_line_is_again_only_if_the_back_line_came_first(sample_cues):
    """돌아갈 후보 뒤 앞 줄 끝에서 지금 줄로 이어 말하면 반복. 단 두 줄을 한 조각에서 처음 같이 들었으면(힌트를 베껴
    앞질러 갔을 수 있음) 배우가 그 두 줄을 처음 차례로 말하는 것일 수 있어 반복으로 보지 않는다."""
    lines = dialogue(sample_cues)
    tail = lines[1].text.split(". ")[1] + " " + lines[2].text     # 1번 끝부분 + 2번

    def run(together):
        al = Aligner(sample_cues)
        al.update(lines[0].text, 3.0, 0.0)
        if together:
            al.update(lines[1].text + " " + lines[2].text, 6.0, 3.0)
        else:
            al.update(lines[1].text, 6.0, 3.0)
            al.update(lines[2].text, 9.0, 6.0)
        al.update(lines[1].text, 12.0, 9.0)                        # 1번으로 돌아갈 후보
        return al, al.update(tail, 15.0, 12.0)

    al, step = run(together=False)
    assert step.again and al.current.id == lines[2].id
    assert not run(together=True)[1].again


def scene(*texts):
    from engine.cue_loader import parse_cues
    rows = [f"{i},{i},dialogue,,{t}" for i, t in enumerate(texts, 1)]
    return parse_cues("\n".join(["id,order,type,speaker,text", *rows]))


def test_one_word_head_of_next_line_moves_after_line_end():
    """새 줄 첫 조각에 한 낱말(자모 prefix_jamo ~ min_jamo 미만)만 있어도, 바로 앞 인식에 지금 줄 끝이 있었고
    그 낱말이 다음 줄 첫머리와 같으면 다음 줄로 (한 조각 기다리던 약 1초를 줄임). 줄 끝을 못 들었으면 기다림."""
    cues = scene("오늘은 날씨가 참 맑구나", "내가 거울을 보면 누가 보일까", "저녁에는 비가 온다고 했어")
    al = Aligner(cues)
    al.update("오늘은 날씨가 참 맑구나")
    step = al.update("내가")
    assert step.status == "move" and al.current.id == 2
    off = Aligner(cues, prefix_jamo=0)
    off.update("오늘은 날씨가 참 맑구나")
    assert off.update("내가").status == "skip" and off.current.id == 1
    early = Aligner(cues)
    early.update("오늘은 날씨가")                 # 지금 줄 끝을 아직 안 들음
    assert early.update("내가").status == "skip" and early.current.id == 1


def test_short_text_skipping_unheard_lines_waits_for_confirmation():
    """안 들린 줄을 건너뛰는 작은 이동인데 인식 글자가 짧으면(short_skip 자모 미만) 한 번 더 확인한 뒤 이동.
    긴 문장이면 예전처럼 바로 이동."""
    cues = scene("오늘은 날씨가 참 맑구나", "시장에 가서 사과를 사 와", "버스는 몇 시에 오니", "미치겠네 정말 너무 덥다")
    al = Aligner(cues)
    al.update("오늘은 날씨가 참 맑구나")
    first = al.update("미치겠네")
    assert first.status == "pending" and al.current.id == 1
    second = al.update("미치겠네 정말")
    assert second.status == "move" and al.current.id == 4
    now = Aligner(cues)
    now.update("오늘은 날씨가 참 맑구나")
    assert now.update("미치겠네 정말 너무 덥다").status == "move" and now.current.id == 4


def test_short_interjections_are_not_counted_as_off_script_speech():
    """대본에 없는 짧은 감탄사(서로 다른 글자가 filler_syl 개보다 적음)는 안 맞는 말로 세지 않음 (11/30 배포본 확인에서
    "뭐? 응. 뭐?", "응? 응?" 두 번으로 애드리브 알림이 났던 것). 글자가 더 다양하면 예전처럼 안 맞는 말."""
    cues = scene("오늘은 날씨가 참 맑구나", "시장에 가서 사과를 사 와", "버스는 몇 시에 오니")
    al = Aligner(cues)
    al.update("오늘은 날씨가 참 맑구나")
    assert al.update("뭐? 응. 뭐?").status == "skip"
    assert al.update("응? 응?").status == "skip"
    assert al.update("아니 그게 무슨 소리야").status == "miss"
    off = Aligner(cues, filler_syl=0)
    off.update("오늘은 날씨가 참 맑구나")
    assert off.update("뭐? 응. 뭐?").status == "miss"


def test_short_skip_check_only_when_lines_could_not_be_said_yet():
    """짧은 조각으로 안 들린 줄을 건너뛰는 이동도, 마지막 확인 뒤 그 줄들을 short_pace(음절/초)로 말할 시간이 지났으면
    바로 옮김. whisper 처럼 결과가 3초마다 오면 짧은 줄 몇 개를 한 조각에 지나가는 게 보통이라 (11/30 whisper 1차
    53.4 → 42.0% 로 떨어졌던 것)."""
    cues = scene("오늘은 날씨가 참 맑구나", "시장에 가서 사과를 사 와", "버스는 몇 시에 오니", "미치겠네 정말 너무 덥다")
    fast = Aligner(cues)
    fast.update("오늘은 날씨가 참 맑구나", end=1.0)
    assert fast.update("미치겠네", end=2.0).status == "pending"       # 1초 만에 두 줄(17음절): 확인
    slow = Aligner(cues)
    slow.update("오늘은 날씨가 참 맑구나", end=1.0)
    step = slow.update("미치겠네", end=5.0)                            # 4초 지남: 두 줄을 말할 수 있었음
    assert step.status == "move" and slow.current.id == 4



def test_saying_a_heard_line_again_in_new_sound_is_again_at_once():
    """앞 줄을 새 소리(그 줄을 들은 조각이 끝나고 reheard_gap 초 넘게 지나 시작한 조각)에서 다시 말하면 확인 한 번으로
    돌아가 반복 (12차, 공식 대본은 줄이 짧아 되풀이한 줄이 조각 하나에만 들어감). 겹치는 조각이 같은 소리를 다시
    알아들은 것은 반복이 아님 (돌아갈 후보로만 남음)."""
    cues = scene("오늘은 날씨가 참 맑구나", "시장에 가서 사과를 사 와", "버스는 몇 시에 오니")

    def run(start, **kw):
        al = Aligner(cues, **kw)
        for k, text in enumerate(["오늘은 날씨가", "오늘은 날씨가 참 맑구나", "참 맑구나 시장에 가서"]):
            al.update(text, 3.0 + k, 0.5 + k)                    # 2.5초 조각을 1초마다
        assert al.current.id == 2
        return al, al.update("오늘은 날씨가 참 맑구나", start + 2.5, start)

    al, step = run(5.5)
    assert step.status == "move" and step.again and al.current.id == 1
    al, step = run(3.0)                                           # 앞 조각들과 소리가 겹침
    assert step.status == "pending" and not step.again and al.current.id == 2
    al, step = run(5.5, reheard=0)
    assert step.status == "pending" and al.current.id == 2


def test_step_extra_is_longest_unexplained_part(sample_cues):
    """Step.extra: 인식 글자 중 근처 대본으로 설명 안 되는 가장 긴 이어진 구간의 자모 수 (머묾 · 이동 · 안 맞음).
    대본대로 말하면 거의 0, 대본에 없는 긴 말이면 그 길이. size 는 들은 말의 자모 수. extra_check=0 이면 안 셈."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues)
    step = al.update(lines[0].text, 3.0)
    assert step.matched and step.extra < 4 and step.size == len(lines[0].jamo)
    tail = al.update(lines[1].text + " 오늘 저녁에는 맛있는 국수를 먹으러 갈까", 6.0)
    assert tail.extra >= 20                     # 대본 줄 뒤에 붙은 대본에 없는 말
    adlib = al.update("오늘 저녁에는 맛있는 국수를 먹으러 갈까", 9.0)
    assert adlib.status == "miss" and adlib.extra >= 20 and adlib.size == adlib.extra
    assert al.update("네", 10.0).extra == 0     # 짧은 글자는 skip
    off = Aligner(sample_cues, extra_check=0)
    off.update(lines[0].text, 3.0)
    assert off.update("오늘 저녁에는 맛있는 국수를 먹으러 갈까", 6.0).extra == 0


def test_speaking_time_ignores_markup():
    """말하는 시간(음절 수)은 괄호 안 인물 이름을 빼고 센다."""
    from engine.aligner import Aligner
    from engine.cue_loader import parse_cues

    cues = parse_cues("id,order,type,speaker,text\n1,1,dialogue,,(김민수) 안녕하세요\n2,2,dialogue,,반갑습니다\n")
    al = Aligner(cues)
    assert al.syl[1] - al.syl[0] == 5


def _echo_run(cues, lines, start, n, **kw):
    """start 줄을 맞춘 뒤 근처 대사 원문을 힌트 순서대로 이어 붙인 결과(힌트 베끼기, 너무 빨라 걸러짐)가 1초마다 n 번,
    소리는 큼. 화면 줄(shown)과 매번의 Step 을 돌려준다."""
    al = Aligner(cues, start_id=lines[start].id, **kw)
    al.update(lines[start].text, 3.0, 0.5)
    echo = " ".join(c.text for c in lines[start:start + 4])
    shown, steps = [], []
    for k in range(n):
        steps.append(al.update("", 4.0 + k, 1.5 + k, loud=True, raw=echo))
        shown.append(al.shown.id)
    return al, shown, steps


def test_echo_pace_moves_only_the_shown_line(sample_cues):
    """힌트 베끼기(걸러진 결과)가 소리가 큰 동안 이어지면 화면 줄만 말 빠르기로 앞으로 간다 (echo_pace). 추적 위치 · Step 은
    끈 것과 같아서 이탈 감지는 그대로이고, 짐작한 줄은 불확실. 기본은 끔."""
    from engine.aligner import UNSURE_CONF
    lines = dialogue(sample_cues)
    off, off_shown, off_steps = _echo_run(sample_cues, lines, 4, 8)
    assert set(off_shown) == {lines[4].id}
    al, shown, steps = _echo_run(sample_cues, lines, 4, 8, echo_pace=4, echo_loud=1)
    assert shown[:2] == [lines[4].id] * 2                     # 베끼기 echo_after(3)번째부터
    assert shown[-1] != lines[4].id and al.current.id == lines[4].id
    assert [s.status for s in steps] == [s.status for s in off_steps] and al.pos == off.pos
    assert al.confidence <= UNSURE_CONF
    assert al.update(lines[4].text, 13.0, 10.5).matched and al.shown.id == lines[4].id   # 들은 말이 오면 짐작을 버림


def test_echo_pace_is_paced_and_bounded(sample_cues):
    """화면 줄은 마지막 확인 뒤 말한 시간 × echo_pace 음절만큼, 추적 위치에서 echo_max 줄까지만 앞으로."""
    lines = dialogue(sample_cues)
    order = [c.id for c in lines]
    slow = _echo_run(sample_cues, lines, 4, 6, echo_pace=1, echo_loud=1)[1][-1]
    fast = _echo_run(sample_cues, lines, 4, 6, echo_pace=4, echo_loud=1)[1][-1]
    assert order.index(lines[4].id) <= order.index(slow) < order.index(fast)
    capped = _echo_run(sample_cues, lines, 4, 30, echo_pace=20, echo_max=2)[1][-1]
    assert capped == lines[6].id


def test_echo_pace_needs_loud_sound_and_stops_at_stage_events(sample_cues):
    """echo_loud=1 이면 소리가 컸던 시간만 말한 시간으로 센다 (조용하면 그대로). 음향 · 암전 · 장면이 바뀌는 곳은 안 넘는다."""
    lines = dialogue(sample_cues)
    al = Aligner(sample_cues, start_id=lines[4].id, echo_pace=4, echo_loud=1)
    al.update(lines[4].text, 3.0, 0.5)
    echo = " ".join(c.text for c in lines[4:8])
    for k in range(8):
        al.update("", 4.0 + k, 1.5 + k, loud=False, raw=echo)
    assert al.shown.id == lines[4].id
    # 109 다음에 음향 큐(110)가 있음: 108 에서 시작하면 109 까지만
    at = next(i for i, c in enumerate(lines) if c.id == 108)
    last = _echo_run(sample_cues, lines, at, 30, echo_pace=20)[1][-1]
    assert last == 109

def test_lead_pace_shows_the_next_line_when_this_line_should_be_over(sample_cues):
    """lead_pace: 지금 줄을 다 말했을 시각이 지나면 화면 줄만 한 줄 앞으로, 불확실로. 추적 위치 · 힌트는 그대로. 기본은 끔."""
    from engine.aligner import UNSURE_CONF
    lines = dialogue(sample_cues)
    off, al = Aligner(sample_cues, start_id=lines[4].id), Aligner(sample_cues, start_id=lines[4].id, lead_pace=1)
    assert not al.lead(100.0)                                       # 아직 들은 말이 없음
    for a in (off, al):
        assert a.update(lines[4].text, 3.0, 0.5).matched
    assert not off.lead(100.0) and off.shown is off.current
    assert not al.lead(2.0) and al.lead(4.0)
    assert al.shown.id == lines[5].id and al.current.id == lines[4].id and al.confidence <= UNSURE_CONF
    assert not al.lead(100.0)                                       # 한 줄까지만
    assert [c.id for c in al.hint_cues()] == [c.id for c in off.hint_cues()]
    al.update(lines[4].text, 6.0, 3.5)                              # 같은 줄을 또 들어도 되돌리지 않음
    assert al.shown.id == lines[5].id
    assert al.update(lines[5].text, 9.0, 6.5).status == "move"      # 실제로 들으면 확실한 줄
    assert al.shown is al.current and al.current.id == lines[5].id and al.confidence > UNSURE_CONF


def test_lead_pace_waits_for_the_rest_of_the_line(sample_cues):
    """남은 글자가 많을수록 늦게 앞당긴다 (남은 음절 / lead_pace 초)."""
    al = Aligner(sample_cues)
    line = max((c for i, c in enumerate(al.items[:-1]) if i not in al.breaks and c.type == "dialogue"), key=lambda c: len(c.jamo))
    at = {}
    for pace in (1, 2):
        al = Aligner(sample_cues, start_id=line.id, lead_pace=pace)
        assert al.update(line.text[:len(line.text) // 2], 3.0, 0.5).matched
        at[pace] = al.lead_at - 3.0
    assert at[1] > 2 and abs(at[1] - 2 * at[2]) < 1e-6


def test_lead_pace_stops_at_stage_events_unsure_lines_and_jumps(sample_cues):
    """음향 · 암전 · 장면 전환 앞, 불확실한 줄, 위치를 맞춘 직후(아직 못 들음), 조각 시각이 없는 입력에서는 안 앞당긴다."""
    lines = dialogue(sample_cues)
    text = {c.id: c.text for c in lines}
    stage = Aligner(sample_cues, start_id=109, lead_pace=1)         # 109 다음은 음향 큐(110)
    assert stage.update(text[109], 3.0, 0.5).matched and not stage.lead(100.0)
    al = Aligner(sample_cues, start_id=lines[4].id, lead_pace=1)
    al.update(lines[4].text, 3.0, 0.5)
    score, al.last_score = al.last_score, 70.0
    assert not al.lead(100.0)
    al.last_score = score
    assert al.lead(100.0) and al.jump_to(lines[4].id)
    assert al.shown is al.current and not al.lead(200.0)
    typed = Aligner(sample_cues, start_id=lines[4].id, lead_pace=1)
    assert typed.update(lines[4].text).matched and not typed.lead(100.0)
