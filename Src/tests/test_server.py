"""화면과 같은 방식으로 WebSocket 에 붙어 회차를 시작해 본다 (가짜 음성인식, 30배속)."""
import json
import time

from conftest import FakeSTT
from fastapi.testclient import TestClient

import server.main as srv


def test_session_over_websocket(sample_cues, silence, monkeypatch):
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setattr(srv, "get_engine", lambda name: FakeSTT([c.text for c in lines[:3]]))
    monkeypatch.setattr(srv, "find_audio_file", lambda cue_path: cue_path)
    monkeypatch.setattr(srv, "load_wav", lambda path: silence)
    monkeypatch.setenv("HELPER_SPEED", "30")

    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "test", "cue_file": "sample_cues.csv"})
        got, deadline = [], time.time() + 10
        while time.time() < deadline and len([m for m in got if m["type"] == "position.update"]) < 3:
            got.append(ws.receive_json())
        ws.send_json({"type": "session.end", "show_id": "test"})

    pos = [m["cue_id"] for m in got if m["type"] == "position.update"]
    assert pos == [c.id for c in lines[:3]]
    assert any(m["type"] == "input.status" for m in got)
    assert any("audio_sec" in m for m in got if m["type"] == "input.status")   # 녹음 재생 위치


def test_health():
    with TestClient(srv.app) as client:
        assert client.get("/health").json()["ok"] is True


def test_session_log(sample_cues, silence, monkeypatch, tmp_path):
    """회차 기록: 시작 정보 · 인식 요청(힌트 큐 번호 포함) · 추적 판단 · 끝이 JSONL 로 남고, 측정 도구로 다시 읽힌다."""
    from eval.metrics import read_records

    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setattr(srv, "get_engine", lambda name: FakeSTT([c.text for c in lines[:3]]))
    monkeypatch.setattr(srv, "find_audio_file", lambda cue_path: cue_path)
    monkeypatch.setattr(srv, "load_wav", lambda path: silence)
    monkeypatch.setenv("HELPER_SPEED", "30")
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))

    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "회차 1", "cue_file": "sample_cues.csv"})
        got, deadline = 0, time.time() + 10
        while time.time() < deadline and got < 3:
            got += ws.receive_json()["type"] == "position.update"
        ws.send_json({"type": "settings.update", "alert_threshold": 5})
        ws.send_json({"type": "session.end", "show_id": "회차 1"})

    [path] = list(tmp_path.glob("*_회차_1.jsonl"))
    deadline = time.time() + 5
    while time.time() < deadline and '"kind": "end"' not in path.read_text(encoding="utf-8"):
        time.sleep(0.05)                     # 인식 스레드가 끝나며 마지막 줄을 씀
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    kinds = [r["kind"] for r in rows]
    assert kinds[0] == "start" and kinds[-1] == "end"
    assert rows[0]["cue_file"] == "sample_cues.csv" and rows[0]["stt"] == "fake"
    assert [r["cue"] for r in rows if r["kind"] == "step"][:3] == [c.id for c in lines[:3]]
    stt = [r for r in rows if r["kind"] == "stt"]
    assert stt[0]["hints"] and stt[0]["text"] == lines[0].text
    assert {"kind": "settings", "alert_threshold": 5}.items() <= next(r for r in rows if r["kind"] == "settings").items()
    assert [r["chunk_end"] for r in read_records(path)] == [r["chunk_end"] for r in stt]


def test_typed_input_session_over_websocket(sample_cues, monkeypatch, tmp_path):
    """화면이 input=text 로 시작하면 음성인식 엔진 없이 test.say 글자로 추적하고, subtitle.send 는 회차 기록에 남긴다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setattr(srv, "get_engine", lambda name: (_ for _ in ()).throw(AssertionError("엔진을 쓰면 안 됨")))
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))

    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "입력", "cue_file": "sample_cues.csv", "input": "text"})
        for c in lines[:2]:
            ws.send_json({"type": "test.say", "text": c.text})
        got, deadline = [], time.time() + 5
        while time.time() < deadline and len([m for m in got if m["type"] == "position.update"]) < 2:
            got.append(ws.receive_json())
        ws.send_json({"type": "subtitle.send", "text": "잠깐만요 바닥이 미끄러워요", "source": "manual"})
        ws.send_json({"type": "session.end", "show_id": "입력"})

    assert [m["cue_id"] for m in got if m["type"] == "position.update"] == [c.id for c in lines[:2]]
    [path] = list(tmp_path.glob("*_입력.jsonl"))
    deadline = time.time() + 3
    while time.time() < deadline and '"kind": "end"' not in path.read_text(encoding="utf-8"):
        time.sleep(0.05)
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["input"] == "text" and rows[-1]["kind"] == "end"
    assert {"kind": "subtitle", "text": "잠깐만요 바닥이 미끄러워요", "source": "manual"}.items() \
        <= next(r for r in rows if r["kind"] == "subtitle").items()


def test_resume_session_after_reconnect(sample_cues, monkeypatch):
    """끊겼다 다시 붙은 화면이 resume 으로 회차를 열면 마지막 위치에서 이어서 추적한다. 녹음 재생 회차는 이어서 못 염."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setenv("HELPER_LOG_DIR", "off")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "이어서", "cue_file": "sample_cues.csv", "input": "text",
                      "resume": True, "resume_cue_id": lines[4].id})
        first = ws.receive_json()
        while first["type"] != "position.update":   # 소리 상태(input.status)는 건너뜀
            first = ws.receive_json()
        assert first["cue_id"] == lines[4].id
        ws.send_json({"type": "test.say", "text": lines[5].text})   # 이어서 다음 줄
        msg = ws.receive_json()
        while msg["type"] != "position.update":
            msg = ws.receive_json()
        assert msg["cue_id"] == lines[5].id
        ws.send_json({"type": "session.start", "show_id": "녹음", "cue_file": "sample_cues.csv", "input": "file",
                      "resume": True, "resume_cue_id": lines[4].id})
        err = ws.receive_json()
        while err["type"] != "engine.error":
            err = ws.receive_json()
        assert err["during"] == "session.start" and "처음부터" in err["message"]


def test_unknown_input_mode_does_not_start(monkeypatch):
    msgs = []
    import pytest
    with pytest.raises(ValueError):
        srv.start_session({"cue_file": "sample_cues.csv", "input": "radio"}, msgs.append)


def test_session_audio_and_position_set(sample_cues, silence, monkeypatch):
    """녹음 재생 회차의 녹음을 GET /session/audio 로 주고, position.set 으로 위치를 맞춘다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setattr(srv, "get_engine", lambda name: FakeSTT([]))
    monkeypatch.setattr(srv, "find_audio_file", lambda cue_path: cue_path)   # 시험용: 큐 파일을 녹음 대신
    monkeypatch.setattr(srv, "load_wav", lambda path: silence)

    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "session.start", "show_id": "t", "cue_file": "sample_cues.csv", "input": "file"})
            ws.receive_json()                                      # 회차가 열릴 때까지
            res = client.get("/session/audio")
            assert res.status_code == 200 and res.headers["content-type"] == "audio/wav"
            ws.send_json({"type": "position.set", "cue_id": lines[4].id})
            got, deadline = None, time.time() + 5
            while time.time() < deadline and got is None:
                m = ws.receive_json()
                got = m if m["type"] == "position.update" else None
            assert got and got["cue_id"] == lines[4].id and got["confidence"] == 1.0
            ws.send_json({"type": "session.start", "show_id": "t2", "cue_file": "sample_cues.csv", "input": "text"})
            ws.receive_json()
            assert client.get("/session/audio").status_code == 404   # 녹음 재생 회차가 아니면 없음
            ws.send_json({"type": "session.end", "show_id": "t2"})


def test_session_start_failure_is_shown_on_screen(monkeypatch):
    """큐 파일이 없거나 키가 없어 회차를 못 열면 서버 로그뿐 아니라 화면에도 engine.error 로 알린다."""
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "x", "cue_file": "없는_대본.csv", "input": "text"})
        msg = ws.receive_json()
        assert msg["type"] == "engine.error" and msg["during"] == "session.start"
        assert "없는_대본.csv" in msg["message"]


def test_session_uses_engine_chunk_defaults(monkeypatch):
    """HELPER_CHUNK_SEC · HELPER_HOP_SEC 를 비우면 음성인식 엔진의 권장 조각 길이 · 간격을 쓴다 (.env 의 'X=' 도 비운 것으로)."""
    from conftest import SAMPLE_CSV

    class Paced(FakeSTT):
        chunk_sec, hop_sec = 2.5, 1.0

    monkeypatch.setattr(srv, "get_engine", lambda name: Paced([]))
    monkeypatch.setenv("HELPER_CHUNK_SEC", "")
    monkeypatch.delenv("HELPER_HOP_SEC", raising=False)
    msg = {"show_id": "t", "cue_file": "c.csv", "cue_csv": SAMPLE_CSV.read_text(encoding="utf-8"), "input": "browser"}
    pipe = srv.start_session(msg, lambda m: None)
    try:
        assert (pipe.chunk_sec, pipe.hop_sec) == (2.5, 1.0)
    finally:
        pipe.stop()
    monkeypatch.setenv("HELPER_HOP_SEC", "2")
    pipe = srv.start_session(msg, lambda m: None)
    try:
        assert (pipe.chunk_sec, pipe.hop_sec) == (2.5, 2.0)
    finally:
        pipe.stop()


def test_listen_set_pauses_typed_session(sample_cues, monkeypatch, tmp_path):
    """화면의 음성인식 멈춤(listen.set)을 엔진이 받는다 (예전에는 '모르는 메시지'로 버려서 서버 마이크 · 녹음 회차는 계속 인식했음).
    멈춘 동안 들어온 글자는 추적하지 않고, 다시 켜면 이어서 추적한다."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "session.start", "show_id": "멈춤", "cue_file": "sample_cues.csv", "input": "text"})
        ws.send_json({"type": "listen.set", "on": False})
        ws.send_json({"type": "test.say", "text": lines[0].text})
        ws.send_json({"type": "listen.set", "on": True})
        ws.send_json({"type": "test.say", "text": lines[1].text})
        got, deadline = [], time.time() + 5
        while time.time() < deadline and not any(m["type"] == "position.update" for m in got):
            got.append(ws.receive_json())
        ws.send_json({"type": "session.end", "show_id": "멈춤"})
    assert [m["cue_id"] for m in got if m["type"] == "position.update"] == [lines[1].id]
    [path] = list(tmp_path.glob("*_멈춤.jsonl"))
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [r["on"] for r in rows if r["kind"] == "listen"] == [False, True]
