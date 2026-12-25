import json

import pytest

from engine.cue_loader import load_cues, parse_cues, to_jamo, to_ui_csv


def test_sample_csv_ui_format(sample_cues):
    assert len(sample_cues) == 30
    assert [c.id for c in sample_cues[:3]] == [101, 102, 103]
    assert sample_cues[0].type == "notice"
    assert sample_cues[2].type == "dialogue" and sample_cues[2].speaker == "민수"


def test_data_format_with_korean_types():
    src = "﻿cue_id,act,scene,type,speaker,text_ko\n1,1,1,대사,민수,안녕하세요.\n2,1,1,가사,민수,바람이 부네\n3,1,1,음향,,문 닫히는 소리\n"
    cues = parse_cues(src)
    assert [(c.id, c.order, c.type) for c in cues] == [(1, 1, "dialogue"), (2, 2, "lyric"), (3, 3, "sound")]


def test_unknown_type_reports_line():
    with pytest.raises(ValueError, match="3번째 줄"):
        parse_cues("id,order,type,speaker,text\n1,1,dialogue,a,b\n2,2,dance,a,b\n")


def test_unknown_columns():
    with pytest.raises(ValueError, match="열 구성"):
        parse_cues("num,line\n1,hello\n")


def test_to_ui_csv_round_trip(sample_cues):
    again = parse_cues(to_ui_csv(sample_cues))
    assert [(c.id, c.type, c.text) for c in again] == [(c.id, c.type, c.text) for c in sample_cues]


def test_jamo_ignores_symbols():
    assert to_jamo("안녕!") == to_jamo("안 녕.") == "ㅇㅏㄴㄴㅕㅇ"


def subtitle_json(contents, language=("kor", "eng")) -> str:
    return json.dumps({"language": list(language), "contents": contents,
                       "advertisements": [{"image_url": "https://example.com/ad.png"}]}, ensure_ascii=False)


def line(idx, kor=None, eng=None, **extra):
    subs = [{"lang": k, "text": v} for k, v in (("kor", kor), ("eng", eng)) if v is not None]
    return {"idx": idx, "subtitles": subs, **extra}


def test_subtitle_json_uses_idx_and_korean_text():
    """오롯플래닛 자막 파일: idx 가 큐 번호, kor 문장이 추적 대사, 순서는 파일 순서."""
    cues = parse_cues("﻿\n" + subtitle_json([line(1, "안녕하세요", "Hello"), line(2, "반갑습니다", "Nice to meet you")]))
    assert [(c.id, c.order, c.type, c.text) for c in cues] == [(1, 1, "dialogue", "안녕하세요"),
                                                              (2, 2, "dialogue", "반갑습니다")]
    assert cues[0].jamo == to_jamo("안녕하세요")


def test_subtitle_json_line_without_korean_is_not_tracked():
    """kor 문장이 비어 있는 줄(영어만 있는 안내 등)은 안내로 두어 위치 추적에 안 쓴다."""
    cues = parse_cues(subtitle_json([line(1, "안녕하세요"), line(2, eng="Intermission"), line(3, "")]))
    assert [(c.id, c.type) for c in cues] == [(1, "dialogue"), (2, "notice"), (3, "notice")]


def test_subtitle_json_half_emoji_is_removed():
    """자막 파일에 반쪽 이모지가 적혀 있으면 그 글자만 뺀다 (UTF-8 로 못 바꿔서 관객에게 보낼 수 없음). 온전한 이모지는 그대로."""
    [half, whole] = parse_cues(subtitle_json([line(1, "안녕 half"), line(2, "안녕 whole")])
                               .replace("half", "\\ud83d").replace("whole", "\\ud83d\\ude00"))
    assert (half.text, whole.text) == ("안녕", "안녕 😀")


def test_subtitle_json_optional_type_and_speaker():
    cues = parse_cues(subtitle_json([line(7, "바람이 부네", type="가사", speaker="민수"), line(8, type="blackout")]))
    assert [(c.id, c.type, c.speaker) for c in cues] == [(7, "lyric", "민수"), (8, "blackout", "")]


def test_subtitle_json_load_file(tmp_path):
    path = tmp_path / "show.json"
    path.write_text(subtitle_json([line(3, "세 시에 만나"), line(4, "좋아")]), encoding="utf-8-sig")
    assert [c.id for c in load_cues(path)] == [3, 4]


@pytest.mark.parametrize("source, message", [
    ('{"contents": [', "읽을 수 없습니다"),
    ('{"language": ["kor"]}', "contents"),
    (subtitle_json([line("1", "안녕")]), "1번째 자막: idx"),
    (subtitle_json([line(1, "안녕"), line(1, "또")]), r"이미 나온 idx\(1\)"),
    (subtitle_json([line(1, "안녕", type="dance")]), "알 수 없는 유형"),
    (subtitle_json([line(1, eng="Hello")], language=("eng",)), "kor 문장이 없습니다"),
])
def test_subtitle_json_errors(source, message):
    with pytest.raises(ValueError, match=message):
        parse_cues(source)


def test_server_reads_subtitle_json_from_screen():
    """화면이 고른 자막 파일 내용(cue_csv 칸)도 그대로 읽는다."""
    import server.main as srv

    cues, path, name = srv.read_cues({"cue_file": "show.json", "cue_csv": subtitle_json([line(5, "안녕")])}, "browser")
    assert [c.id for c in cues] == [5] and path is None and name == "show.json"


def test_markup_is_not_tracked():
    """자막 서식 (12/3 회의): 괄호 안 인물 이름(휴대폰 파란색) · 꺾쇠 안 글자(주황색)는 배우가 말하지 않아 추적 글자에서 뺀다.
    화면 · 관객에게 보이는 글자(text)는 그대로."""
    cues = parse_cues(subtitle_json([
        line(1, "(민수) 안녕하세요"),
        line(2, "(민수) 가자\n(지영) 어디로?"),           # 한 큐에 두 사람
        line(3, "＜1막＞ 바람이 부네", type="가사"),
        line(4, "<음악: 바람의 노래>"),                     # 말할 글자가 없으면 안내 (추적 안 함)
        line(5, "(웃음)", type="대사"),
    ]))
    assert cues[0].text == "(민수) 안녕하세요" and cues[0].spoken == "안녕하세요"
    assert cues[0].jamo == to_jamo("안녕하세요")
    assert cues[1].jamo == to_jamo("가자 어디로?")
    assert cues[2].jamo == to_jamo("바람이 부네") and cues[2].type == "lyric"
    assert [(c.id, c.type) for c in cues[3:]] == [(4, "notice"), (5, "notice")]


def test_markup_in_csv_and_plain_text_unchanged():
    src = "cue_id,act,scene,type,speaker,text_ko\n1,1,1,대사,민수,(민수) 세 시에 만나\n2,1,1,대사,,<효과음>\n3,1,1,대사,,그냥 대사\n"
    cues = parse_cues(src)
    assert cues[0].jamo == to_jamo("세 시에 만나") and [c.type for c in cues] == ["dialogue", "notice", "dialogue"]
    assert cues[2].spoken == "그냥 대사" and cues[2].jamo == to_jamo("그냥 대사")


HEAD, ROWS = "id,order,type,speaker,text\n", "1,1,dialogue,가,안녕하세요\n2,2,dialogue,나,반갑습니다\n"


@pytest.mark.parametrize("source", [
    HEAD + ROWS + ",,,,\n,,,,\n",                                      # 엑셀이 남긴 빈 줄
    ",,,,\n" + HEAD + "  \n" + ROWS + " \n",                           # 띄어쓰기만 있는 줄, 제목 앞의 빈 줄
    "id, order, type, speaker, text\n" + ROWS,                          # 제목 줄에 띄어쓰기
    HEAD + ROWS.replace("1,1,", "1.0,1.0,").replace("2,2,", " 2 ,2.0,"),
    HEAD + ROWS.replace("1,1,", "1,,").replace("2,2,", "2,,"),            # 순서 칸이 빔: 파일 순서
    (HEAD + ROWS).replace("\n", "\r"), (HEAD + ROWS).replace("\n", "\r\n"),
    HEAD + ROWS.replace("안녕하세요", "안녕하세요,,"),                      # 제목보다 칸이 많은 줄
    '{"contents": [{"idx": 1.0, "subtitles": [{"lang": "kor", "text": "안녕하세요"}]}, '
    '{"idx": 2.0, "subtitles": [{"lang": "kor", "text": "반갑습니다"}]}]}',
])
def test_files_the_screen_opens_also_open_here(source):
    """화면(cues.ts)이 여는 파일은 엔진도 연다. 다르면 '2줄'로 보인 뒤 시작을 눌러야 오류가 났음."""
    assert [(c.id, c.type, c.text) for c in parse_cues(source)] == [(1, "dialogue", "안녕하세요"), (2, "dialogue", "반갑습니다")]


@pytest.mark.parametrize("source, message", [
    (HEAD + ROWS + "1,3,dialogue,가,또\n", r"4번째 줄: 앞에서 이미 나온 id\(1\)"),
    (HEAD + ROWS + ",,,,\n1.0,3,dialogue,가,또\n", r"4번째 줄: 앞에서 이미 나온 id\(1\)"),   # 줄 번호는 빈 줄을 뺀 것 (화면과 같음)
    (HEAD + ROWS + ",3,dialogue,가,번호 없음\n", "4번째 줄: 큐 번호"),
    (HEAD + "1.5,1,dialogue,가,나\n", "2번째 줄: 큐 번호"),
    (HEAD + "nan,1,dialogue,가,나\n", "2번째 줄: 큐 번호"),
    (HEAD + "1,inf,dialogue,가,나\n", "2번째 줄: 큐 번호"),
    (HEAD, "대본 줄이 없습니다"), ("", "빈 파일"), (" \n,,\n", "빈 파일"),
])
def test_csv_errors(source, message):
    with pytest.raises(ValueError, match=message):
        parse_cues(source)
