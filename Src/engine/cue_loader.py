"""① 큐 시트 로더 + 정규화.

두 가지 CSV 열 구성과 오롯플래닛 자막 파일(JSON)을 받는다.
- 화면(ui/src/cues.ts) 형식: id, order, type, speaker, text
- 1차 데이터 형식:          cue_id, act, scene, type, speaker, text_ko
- 자막 파일(JSON):           {"language": [...], "contents": [{"idx": 1, "subtitles": [{"lang": "kor", "text": ...}]}]}
                             (parse_subtitle_json 참고. 내용이 "{" 로 시작하면 자막 파일로 본다)
유형은 dialogue/lyric/sound/blackout/notice 또는 대사/가사/음향/암전/안내.

자막 서식 (12/3 회의): 오롯플래닛 자막은 괄호 안에 인물 이름을 넣고(휴대폰에서 파란색), 꺾쇠 안 글자는 주황색으로 보인다.
배우가 말하지 않는 글자라 위치 추적 · 말하는 시간 · 음성인식 힌트에서는 뺀다 (spoken_text). 화면과 관객에게는 원래 글자 그대로.
추적하는 유형(대사 · 가사)인데 빼고 나면 말할 글자가 없는 줄(예: "<음악: 제목>", "(웃음)")은 안내로 둬서 추적하지 않는다.
"""
import csv
import io
import json
import re
from dataclasses import dataclass

from jamo import h2j, j2hcj

from .numbers import read_numbers

TYPE_ALIASES = {
    "dialogue": "dialogue", "대사": "dialogue",
    "lyric": "lyric", "가사": "lyric",
    "sound": "sound", "음향": "sound",
    "blackout": "blackout", "암전": "blackout",
    "notice": "notice", "안내": "notice",
}
# 소리로 위치를 알 수 있는 큐
TRACK_TYPES = ("dialogue", "lyric")
# 자막 서식: 괄호 · 꺾쇠 안 글자 (반각 · 전각). 겹친 괄호는 쓰지 않는다고 보고 한 겹만
MARKUP = re.compile(r"\([^()]*\)|（[^（）]*）|<[^<>]*>|＜[^＜＞]*＞|〈[^〈〉]*〉")


def spoken_text(text: str) -> str:
    """배우가 말하는 글자만: 괄호 · 꺾쇠 안 글자(인물 이름 같은 자막 서식)를 뺀다. "(민수) 안녕" → "안녕"."""
    return re.sub(r"\s+", " ", MARKUP.sub(" ", text or "")).strip()


@dataclass
class Cue:
    id: int
    order: int
    type: str       # dialogue / lyric / sound / blackout / notice
    speaker: str
    text: str
    jamo: str = ""  # 정규화 + 자모 분해 (추적용, 서식 뺀 글자)
    scene: str = ""  # 막-장 ("1-2"). act · scene 열이 있을 때만 (놓친 뒤 다시 찾는 범위를 장면으로 제한)

    @property
    def spoken(self) -> str:
        """배우가 말하는 글자 (서식 뺌). 말하는 시간 · 음성인식 힌트용"""
        return spoken_text(self.text)


def tracked_type(ctype: str, text: str) -> str:
    """추적하는 유형인데 서식을 빼면 말할 글자가 없으면 안내로 (추적 안 함)."""
    return "notice" if ctype in TRACK_TYPES and not normalize(spoken_text(text)) else ctype


def normalize(text: str) -> str:
    """숫자를 한글 읽기로 바꾸고(numbers.py, "3시" → "세시") 기호·공백을 빼서 한글·영문·숫자만 남긴다."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", read_numbers(text or ""))


def syllables(text: str) -> int:
    """한글 음절 수 (숫자는 읽는 소리로 셈: "3시 30분" = 5). 말하는 데 드는 시간 계산용."""
    return len(re.findall(r"[가-힣]", read_numbers(text or "")))


def to_jamo(text: str) -> str:
    return j2hcj(h2j(normalize(text)))


def parse_cues(source: str) -> list[Cue]:
    """CSV 또는 자막 파일(JSON) 문자열 → Cue 목록 (order 순). 형식이 틀리면 ValueError (줄 번호 포함)."""
    if source.lstrip("﻿ \t\r\n").startswith("{"):
        return parse_subtitle_json(source)
    # 빈 줄(엑셀이 남긴 ",,,,", 띄어쓰기만 있는 줄)은 건너뛴다. 줄 번호는 화면(cues.ts)과 같게 남은 줄로 셈
    rows = [r for r in csv.reader(io.StringIO(source.lstrip("﻿"), newline=None)) if any(cell.strip() for cell in r)]
    if not rows:
        raise ValueError("빈 파일입니다.")
    header, body = [name.strip() for name in rows[0]], rows[1:]
    cols = set(header)
    if {"id", "order", "type", "text"} <= cols:
        id_col, order_col, text_col = "id", "order", "text"
    elif {"cue_id", "type", "text_ko"} <= cols:
        id_col, order_col, text_col = "cue_id", None, "text_ko"
    else:
        raise ValueError(f"알 수 없는 열 구성: {sorted(cols)}")
    if not body:
        raise ValueError("대본 줄이 없습니다. 제목 줄 아래에 대사를 넣어 주세요")

    cues, seen = [], set()
    for i, cells in enumerate(body):
        line, r = i + 2, {name: cell.strip() for name, cell in zip(header, cells)}
        try:
            cid = whole(r.get(id_col, ""))
            order = whole(r.get(order_col) or "0") if order_col else i + 1   # 순서 칸이 비면 화면처럼 0
        except ValueError:
            raise ValueError(f"{line}번째 줄: 큐 번호가 숫자가 아닙니다.") from None
        if cid in seen:            # 번호로 줄을 찾으므로 겹치면 송출 · 위치 맞추기가 다른 줄로 감
            raise ValueError(f"{line}번째 줄: 앞에서 이미 나온 id({cid})입니다.")
        seen.add(cid)
        ctype = TYPE_ALIASES.get(r.get("type", ""))
        if ctype is None:
            raise ValueError(f'{line}번째 줄: 알 수 없는 유형 "{r.get("type", "")}"')
        text = r.get(text_col, "")
        ctype = tracked_type(ctype, text)
        act, scene = r.get("act", ""), r.get("scene", "")
        cues.append(Cue(cid, order, ctype, r.get("speaker", ""), text, to_jamo(spoken_text(text)),
                        f"{act}-{scene}" if act or scene else ""))
    return sorted(cues, key=lambda c: c.order)


def whole(cell: str) -> int:
    """번호 칸 → 정수. 엑셀이 "1.0" 으로 적은 것도 받는다. 숫자가 아니거나 1.5 면 ValueError."""
    try:
        return int(cell)
    except ValueError:
        if not float(cell).is_integer():
            raise
        return int(float(cell))


def parse_subtitle_json(source: str, lang: str = "kor") -> list[Cue]:
    """오롯플래닛 자막 파일(JSON) → Cue 목록 (#46).

    - idx 를 큐 번호로 쓴다. 송출 신호 index 의 subtitle_idx 와 같은 번호라 번호 연결표가 필요 없다
    - 순서는 파일에 적힌 순서. idx 가 겹치면 송출 번호가 헷갈려서 오류
    - 추적 대사는 lang(기본 kor) 문장. 그 언어 문장이 비어 있는 줄은 안내(notice)로 두어 추적하지 않는다
    - 자막 파일에는 유형과 화자가 없어서 대사(dialogue)로 본다. 줄에 type, speaker 칸이 있으면 그 값을 쓴다
      (우리가 더해 쓰는 칸. 가사 줄에 type 을 적어 두면 노래 구간에서 이탈 알림을 끈다)
    - 다른 언어 문장과 advertisements 는 위치 추적에 쓰지 않아 읽지 않는다
    """
    try:
        data = read_json(source.lstrip("﻿"))
    except json.JSONDecodeError as e:
        raise ValueError(f"자막 파일(JSON)을 읽을 수 없습니다: {e.lineno}번째 줄 {e.msg}") from None
    contents = data.get("contents") if isinstance(data, dict) else None
    if not isinstance(contents, list) or not contents:
        raise ValueError('자막 파일에 "contents" 목록이 없습니다.')

    cues, seen = [], set()
    for i, item in enumerate(contents):
        n = i + 1
        idx = item.get("idx") if isinstance(item, dict) else None
        if isinstance(idx, float) and idx.is_integer():     # 1.0
            idx = int(idx)
        if isinstance(idx, bool) or not isinstance(idx, int):
            raise ValueError(f"{n}번째 자막: idx가 숫자가 아닙니다.")
        if idx in seen:
            raise ValueError(f"{n}번째 자막: 앞에서 이미 나온 idx({idx})입니다.")
        seen.add(idx)
        subs = item.get("subtitles") or []
        text = next((str(s.get("text") or "").strip() for s in subs
                     if isinstance(s, dict) and s.get("lang") == lang), "")
        raw_type = str(item.get("type") or "").strip()
        ctype = TYPE_ALIASES.get(raw_type) if raw_type else ("dialogue" if text else "notice")
        if ctype is None:
            raise ValueError(f'{n}번째 자막 (idx {idx}): 알 수 없는 유형 "{raw_type}"')
        ctype = tracked_type(ctype, text)
        cues.append(Cue(idx, n, ctype, str(item.get("speaker") or "").strip(), text, to_jamo(spoken_text(text))))
    if not any(c.text for c in cues):
        raise ValueError(f"자막 파일에 {lang} 문장이 없습니다 (위치 추적에 쓰는 언어).")
    return cues


HALF_CHAR = re.compile(r"\\u[dD][89a-fA-F]")   # JSON 에 \ud83d 처럼 적은 글자. 둘이 짝이어야 이모지 하나가 된다


def read_json(source: str):
    """JSON 글자 → 값. 짝 없는 반쪽 이모지는 뺀다. UTF-8 로 못 바꾸는 글자라, 그대로 두면 관객 · 오퍼레이터에게 보낼 때와
    회차 기록에 쓸 때 오류가 난다 (자막 하나에 관객 휴대폰 전부가 멈췄음, 12/24)."""
    data = json.loads(source)
    if HALF_CHAR.search(source):
        data = json.loads(json.dumps(data, ensure_ascii=False).encode("utf-8", "ignore"))
    return data


def load_cues(path) -> list[Cue]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return parse_cues(f.read())


def to_ui_csv(cues: list[Cue]) -> str:
    """화면 형식 CSV (id, order, type, speaker, text) 로 내보내기."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "order", "type", "speaker", "text"])
    for c in cues:
        w.writerow([c.id, c.order, c.type, c.speaker, c.text])
    return buf.getvalue()
