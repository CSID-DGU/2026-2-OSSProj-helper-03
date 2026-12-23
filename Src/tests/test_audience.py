"""관객 휴대폰 자막 화면: 오퍼레이터가 송출한 줄이 /audience 로 붙은 휴대폰에 바로 간다."""
import time

import pytest
from fastapi.testclient import TestClient

import server.main as srv
from server.audience import cue_message, hub, song_block, subtitle_text
from engine.cue_loader import Cue


def test_subtitle_text_format():
    """대사는 [화자], 가사는 ♪로 감쌈, 음향은 주황(desc), 암전은 화면 끔."""
    assert subtitle_text(Cue(1, 1, "dialogue", "민수", "안녕")) == "[민수] 안녕"
    assert subtitle_text(Cue(2, 2, "dialogue", "", "안녕")) == "안녕"
    assert subtitle_text(Cue(3, 3, "lyric", "지영", "♪ 창밖에 비가")) == "♪ 창밖에 비가 ♪"
    assert cue_message(Cue(4, 4, "sound", "", "(빗소리)"), "t")["tone"] == "desc"
    assert cue_message(Cue(5, 5, "blackout", "", "(암전)"), "t")["kind"] == "blank"


def lyrics(n: int, start: int = 1) -> list[Cue]:
    return [Cue(start + i, start + i, "lyric", "", f"가사 {i + 1}") for i in range(n)]


def test_song_block_sizes():
    """이어진 가사는 3 ~ 4줄씩 고르게 (5줄은 3 · 2), 대사 줄에서 끊김, 가사가 아니면 한 줄."""
    def sizes(n):
        cues, out, i = lyrics(n), [], 0
        while i < n:
            block = song_block(cues, cues[i].id)
            out.append(len(block))
            i += len(block)
        return out

    assert [sizes(n) for n in range(1, 12)] == [
        [1], [2], [3], [4], [3, 2], [3, 3], [4, 3], [4, 4], [3, 3, 3], [4, 3, 3], [4, 4, 3]]
    line = Cue(10, 10, "dialogue", "민수", "안녕")
    cues = lyrics(2) + [line] + lyrics(3, start=11)
    assert [c.id for c in song_block(cues, 2)] == [1, 2]          # 대사 앞에서 끊김
    assert [c.id for c in song_block(cues, 12)] == [11, 12, 13]
    assert song_block(cues, 10) == [line]
    assert song_block(cues, 99) == []


def test_cue_message_song_block():
    """가사를 보내면 묶음 줄을 줄바꿈으로 한 번에. 전체 큐가 없으면 그 줄만."""
    cues = lyrics(7)
    assert cue_message(cues[5], "t", cues)["text"] == "♪ 가사 5 ♪\n♪ 가사 6 ♪\n♪ 가사 7 ♪"
    assert cue_message(cues[0], "t", cues)["text"].count("\n") == 3
    assert cue_message(cues[5], "t")["text"] == "♪ 가사 6 ♪"


def next_kind(ws, kind, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = ws.receive_json()
        if msg["kind"] == kind:
            return msg
    raise AssertionError(f"{kind} 를 못 받음")


def test_audience_gets_sent_lines(sample_cues, monkeypatch):
    """회차 시작 → 큐 송출 → 임시 자막 → 화면 비우기 → 회차 끝이 순서대로 가고, 늦게 붙은 휴대폰은 지금 줄을 받는다."""
    monkeypatch.setenv("HELPER_OUTPUT", "off")
    monkeypatch.setenv("HELPER_ACCESS_CODE", "")
    hub.current = {"type": "audience.subtitle", "kind": "none", "show_id": None, "text": "", "tone": "line", "at": 0}
    line = next(c for c in sample_cues if c.type == "dialogue")
    sound = next(c for c in sample_cues if c.type == "sound")

    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone:
        assert phone.receive_json()["kind"] == "none"            # 붙자마자 지금 상태
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "session.start", "show_id": "관객", "cue_file": "sample_cues.csv", "input": "text"})
            assert next_kind(phone, "none")["show_id"] == "관객"
            ws.send_json({"type": "cue.send", "cue_id": line.id})
            got = next_kind(phone, "line")
            assert got["text"] == subtitle_text(line) and got["tone"] == "line"
            with client.websocket_connect("/audience") as late:   # 늦게 붙은 휴대폰
                assert late.receive_json()["text"] == subtitle_text(line)
            ws.send_json({"type": "cue.send", "cue_id": sound.id})
            assert next_kind(phone, "line")["tone"] == "desc"
            ws.send_json({"type": "subtitle.send", "text": "잠깐만요", "source": "manual"})
            assert next_kind(phone, "line")["text"] == "잠깐만요"
            ws.send_json({"type": "screen.clear"})
            next_kind(phone, "blank")
            ws.send_json({"type": "session.end", "show_id": "관객"})
            assert next_kind(phone, "end")["show_id"] == "관객"


def test_audience_limit(monkeypatch):
    """HELPER_AUDIENCE_MAX 대를 넘으면 닫고, 0 이면 관객 화면을 끈다."""
    monkeypatch.setenv("HELPER_AUDIENCE_MAX", "1")
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as first:
        first.receive_json()
        with client.websocket_connect("/audience") as second:
            assert second.receive()["type"] == "websocket.close"
    monkeypatch.setenv("HELPER_AUDIENCE_MAX", "0")
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone:
        assert phone.receive()["type"] == "websocket.close"


@pytest.mark.parametrize("send", [lambda ws: ws.send_text('{"type": "session.end"}'), lambda ws: ws.send_bytes(b"x" * 100)])
def test_audience_that_sends_anything_is_closed(send):
    """관객 화면은 보내는 것이 없다. 무엇이든 보내면 닫아서 엔진 자원을 잡고 있지 못하게 하고, 다른 휴대폰은 그대로 둔다."""
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone, client.websocket_connect("/audience") as other:
        phone.receive_json(), other.receive_json()
        send(other)
        assert other.receive() == {"type": "websocket.close", "code": 1008, "reason": "read only"}
        assert len(hub.clients) == 1
