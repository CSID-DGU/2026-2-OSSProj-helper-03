"""화면과 같은 방식으로 WebSocket 에 붙어 회차를 시작해 본다 (가짜 음성인식, 30배속)."""
import json
import threading
import time

import pytest
from conftest import FakeSTT
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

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


# ── 같은 화면이 다시 붙었을 때: 회차 넘겨받기, 시간 제한 마감 유지 (client_id) ──

@pytest.fixture
def clean_seats():
    """client_id 별 기록(넘겨받기 자리 · 마감)은 서버가 켜져 있는 동안 남으므로 테스트마다 비운다."""
    def clear():
        srv._seats.clear()
        srv._deadlines.clear()
        srv._newest.clear()
        srv._on_air = None
        srv._aired = (None, {}, None)

    clear()
    yield
    clear()


def start_text(show_id: str = "t", **kw) -> dict:
    return {"type": "session.start", "show_id": show_id, "cue_file": "sample_cues.csv", "input": "text", **kw}


def wait_for(ws, *kinds: str, limit: int = 50) -> dict:
    """이 종류의 메시지가 올 때까지 받는다 (회차가 돌면 input.status 가 1초마다 와서 오래 막히지 않는다).
    회차의 첫 input.status 는 엔진이 회차를 등록하기 전에 올 수 있어, 여는 중인 회차가 없을 때까지 더 기다린다."""
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] in kinds:
            while ws.portal.call(lambda: srv._starting):   # 엔진의 이벤트 루프에서 물어봐야 등록까지 끝난 것이 확실함
                time.sleep(0.002)
            return msg
    raise AssertionError(f"{kinds} 가 오지 않음")


def close_code(ws, timeout: float = 5.0) -> int | None:
    """서버가 이 연결을 닫을 때까지 받고 닫기 코드를 돌려준다. 안 닫히면 None (받기가 끝없이 막히지 않게 따로 돌림)."""
    codes: list[int] = []

    def run():
        try:
            while True:
                ws.receive_json()
        except WebSocketDisconnect as ex:
            codes.append(ex.code)

    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    return codes[0] if codes else None


def test_same_client_takes_over_its_old_session(sample_cues, monkeypatch, clean_seats):
    """와이파이가 순간 끊기면 화면은 새 연결로 다시 붙는데 엔진은 예전 연결이 끊긴 줄 모른다. 같은 client_id 로 이어 열면
    동시 회차 제한에 자기 자신이 걸리지 않고 예전 회차를 넘겨받으며, 예전 연결은 4409 로 닫는다 (QA 12/23)."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(start_text("a", client_id="page-1", resume=True, resume_cue_id=lines[2].id))
            first = wait_for(b, "position.update", "engine.error")
            assert first["type"] == "position.update" and first["cue_id"] == lines[2].id
            assert close_code(a) == srv.CLOSE_TAKEN == 4409
            assert len(srv._live) == 1                         # 예전 회차는 멈추고 새 회차 하나만
            b.send_json({"type": "test.say", "text": lines[3].text})
            assert wait_for(b, "position.update")["cue_id"] == lines[3].id
            b.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live and not srv._seats and srv._starting == 0


def test_takeover_also_on_fresh_start(monkeypatch, clean_seats):
    """이어 열기가 아니라 처음부터 다시 시작해도(화면에서 '처음으로' 뒤 시작) 같은 화면이면 넘겨받는다."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(start_text("a", client_id="page-1"))
            assert wait_for(b, "input.status", "engine.error")["type"] == "input.status"
            assert close_code(a) == 4409
            b.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live and not srv._seats


def test_other_client_is_still_refused(sample_cues, monkeypatch, clean_seats):
    """client_id 가 다른 화면은 지금처럼 동시 회차 제한에 걸리고(busy 표시), 돌고 있던 회차는 그대로 돈다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(start_text("b", client_id="page-2", resume=True, resume_cue_id=line.id))
            err = wait_for(b, "engine.error", "input.status")
            assert err["type"] == "engine.error" and err["during"] == "session.start" and err["busy"] is True
            assert "다른 사람" in err["message"]
            a.send_json({"type": "test.say", "text": line.text})     # a 의 회차는 살아 있음
            assert wait_for(a, "position.update")["cue_id"] == line.id
            a.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live and not srv._seats


@pytest.mark.parametrize("first, second", [(None, None), ("page-1", None), (None, "page-1")])
def test_without_client_id_nothing_changes(sample_cues, monkeypatch, clean_seats, first, second):
    """client_id 를 안 보내는 쪽(예전 화면 · 평가 도구)이 끼면 넘겨받지 않는다: 두 번째 연결은 지금처럼 거절."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    ids = [{"client_id": c} if c else {} for c in (first, second)]
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", **ids[0]))
            wait_for(a, "input.status")
            b.send_json(start_text("a", resume=True, resume_cue_id=line.id, **ids[1]))
            err = wait_for(b, "engine.error", "input.status")
            assert err["type"] == "engine.error" and "다른 사람" in err["message"]
            a.send_json({"type": "test.say", "text": line.text})
            assert wait_for(a, "position.update")["cue_id"] == line.id
            a.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live and not srv._seats
    if not first and not second:
        assert not srv._deadlines


@pytest.mark.parametrize("client_id", [123, "", "x" * 101, ["page-1"]])
def test_odd_client_id_is_ignored(monkeypatch, clean_seats, client_id):
    """글자가 아니거나 비었거나 너무 긴 client_id 는 없는 것으로 본다."""
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "60")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text(client_id=client_id))
        wait_for(ws, "input.status")
        assert not srv._seats and not srv._deadlines
        ws.send_json({"type": "session.end", "show_id": "t"})


def test_resume_keeps_the_deadline(monkeypatch, clean_seats):
    """회차 시간 제한은 이어 열어도 처음 시작부터 센다. 예전에는 이어 열 때마다 처음부터 다시 세어져서
    30초 제한 회차가 끊김 두 번에 67초를 돌았다 (QA 12/23)."""
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "3")
    began = time.monotonic()
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a:
            a.send_json(start_text(client_id="page-1"))
            wait_for(a, "input.status")
            deadline = srv._deadlines["page-1"]
            time.sleep(max(0.0, began + 2.0 - time.monotonic()))
        with client.websocket_connect("/ws") as b:                # 끊겼다 다시 붙음 (엔진이 끊긴 것을 아는 경우)
            b.send_json(start_text(client_id="page-1", resume=True))
            wait_for(b, "input.status")
            assert srv._deadlines["page-1"] == deadline            # 마감은 그대로
            err = wait_for(b, "engine.error")
            took = time.monotonic() - began
            assert err["during"] == "limit" and "3초" in err["message"]
    assert 2.9 <= took < 4.5, took                                 # 다시 세면 2 + 3 = 5초 뒤
    assert not srv._live and not srv._seats


def test_fresh_start_and_session_end_reset_the_deadline(monkeypatch, clean_seats):
    """이어 열기가 아닌 새 시작은 마감을 새로 잡고, session.end 로 끝내면 기억을 지운다."""
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "60")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text(client_id="page-1"))
        ws.send_json({"type": "screen.clear", "n": 1})
        ack_of(ws, 1)                                              # 새로 연 회차의 상태인지 앞 회차가 남긴 것인지 알 수 없어, 답을 기다림
        first = srv._deadlines["page-1"]
        time.sleep(0.05)
        ws.send_json(start_text(client_id="page-1"))
        ws.send_json({"type": "screen.clear", "n": 2})
        ack_of(ws, 2)
        assert srv._deadlines["page-1"] > first
        ws.send_json({"type": "session.end", "show_id": "t"})
        ws.send_json(start_text(input="radio"))                    # 답(오류)이 오면 session.end 는 처리된 뒤
        wait_for(ws, "engine.error")
        assert "page-1" not in srv._deadlines


def test_resume_after_the_deadline_is_refused(monkeypatch, clean_seats):
    """마감이 지난 뒤의 이어 열기는 열지 않고 limit 오류. 끊긴 동안 마감이 지난 경우도 같다. 새로 시작하면 다시 열린다."""
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.4")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a:
            a.send_json(start_text(client_id="page-1"))
            wait_for(a, "input.status")
        time.sleep(0.6)                                            # 끊긴 동안 마감이 지남
        with client.websocket_connect("/ws") as b:
            b.send_json(start_text(client_id="page-1", resume=True))
            err = wait_for(b, "engine.error", "input.status")
            assert err["type"] == "engine.error" and err["during"] == "limit" and "0.4초" in err["message"]
            assert not srv._live
            b.send_json(start_text(client_id="page-2", resume=True))   # 기록이 없는 화면의 이어 열기는 새 마감으로 열림
            assert wait_for(b, "input.status", "engine.error")["type"] == "input.status"
            assert wait_for(b, "engine.error")["during"] == "limit"    # 0.4초 뒤 제한으로 멈춤
            time.sleep(0.05)                                           # 타이머는 마감보다 몇 ms 먼저 울릴 수 있음
            b.send_json(start_text(client_id="page-2", resume=True))   # 제한으로 멈춘 회차도 이어 열 수 없음
            assert wait_for(b, "engine.error", "input.status")["during"] == "limit"
            b.send_json(start_text(client_id="page-1"))                # 새 시작은 열림
            assert wait_for(b, "input.status", "engine.error")["type"] == "input.status"
    assert not srv._live


def test_old_deadlines_are_forgotten(monkeypatch, clean_seats):
    """지난 지 오래된 마감은 다음 회차 시작 때 지운다 (기록이 끝없이 쌓이지 않게)."""
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "60")
    now = time.monotonic()
    srv._deadlines.update({"long-ago": now - srv.DEADLINE_KEEP_SEC - 1, "just-passed": now - 1, "running": now + 30})
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text(client_id="page-1"))
        wait_for(ws, "input.status")
        assert set(srv._deadlines) == {"just-passed", "running", "page-1"}
        ws.send_json({"type": "session.end", "show_id": "t"})


# ── 관객 화면은 회차를 연 화면만 바꾼다 ──

def done(ws):
    """앞서 보낸 메시지를 서버가 다 처리할 때까지 (순서대로 처리하므로, 못 여는 회차를 보내 오류가 오면 앞의 것은 끝난 것)."""
    ws.send_json(start_text("x", input="radio"))
    wait_for(ws, "engine.error")


FROM_OUTSIDE = [{"type": "session.end", "show_id": "b"}, {"type": "screen.clear"}, {"type": "cue.send", "cue_id": 102},
                {"type": "subtitle.send", "text": "시험 자막", "source": "manual"}]


@pytest.mark.parametrize("ids", [{}, {"client_id": "page-2"}], ids=["client_id 없음", "client_id 있음"])
@pytest.mark.parametrize("sent", FROM_OUTSIDE, ids=[m["type"] for m in FROM_OUTSIDE])
def test_rejected_person_cannot_change_audience_screen(sample_cues, monkeypatch, clean_seats, sent, ids):
    """공연 중(A)에 다른 사람(B)이 시작했다가 거절된 뒤 누른 것이 A 의 관객에게 나가면 안 된다. 예전에는 B 가 '처음으로'만
    눌러도 A 의 관객 휴대폰이 모두 '공연이 끝났습니다'로 바뀌었음 (12/23 엔진 점검). 송출 신호도 안 나간다."""
    from engine.output import LogChannel

    channel = LogChannel()
    monkeypatch.setattr(srv, "make_channel", lambda: channel)
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            a.send_json({"type": "cue.send", "cue_id": line.id})
            a.send_json({"type": "position.set", "cue_id": line.id})
            wait_for(a, "position.update")
            shown, signals = srv.audience.current, len(channel.sent)
            assert shown["kind"] == "line"
            b.send_json(sent)                                      # 시작을 누르기 전에도
            b.send_json(start_text("b", **ids))
            assert wait_for(b, "engine.error")["busy"] is True
            b.send_json(sent)
            done(b)
            assert srv.audience.current == shown and len(channel.sent) == signals
            a.send_json({"type": "session.end", "show_id": "a"})
            done(a)
            assert srv.audience.current["kind"] == "end"           # A 가 끝내면 끝


@pytest.mark.parametrize("ids", [{}, {"client_id": "page-1"}], ids=["client_id 없음", "client_id 있음"])
def test_show_stopped_by_the_limit_can_still_end(monkeypatch, clean_seats, ids):
    """시간 제한으로 멈춘 회차의 '처음으로'는 관객 화면을 '끝'으로 바꾼다. 그사이 다른 사람이 회차를 열었으면 바꾸지 않는다."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", **ids))
            assert wait_for(a, "engine.error")["during"] == "limit"
            a.send_json({"type": "session.end", "show_id": "a"})
            done(a)
            assert srv.audience.current["kind"] == "end" and srv.audience.current["show_id"] == "a"

            a.send_json(start_text("a", **ids))
            assert wait_for(a, "engine.error")["during"] == "limit"
            monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0")
            b.send_json(start_text("b"))
            wait_for(b, "input.status")
            a.send_json({"type": "session.end", "show_id": "a"})
            done(a)
            assert srv.audience.current["kind"] == "none" and srv.audience.current["show_id"] == "b"


def send_by_hand(ws, cue_id: int) -> list[tuple]:
    """대본 줄 · 직접 쓴 자막 · 비우기를 차례로 보내고 (나갔는지, 그때 관객 화면의 종류와 공연 이름)을 모은다."""
    got = []
    for n, msg in enumerate([{"type": "cue.send", "cue_id": cue_id}, {"type": "subtitle.send", "text": "잠깐만요", "source": "manual"}, {"type": "screen.clear"}]):
        ws.send_json({**msg, "n": n})
        got.append((ack_of(ws, n).get("why", "나감"), srv.audience.current["kind"], srv.audience.current["show_id"]))
    return got


BY_HAND = [("나감", "line", "가"), ("나감", "line", "가"), ("나감", "blank", "가")]


@pytest.fixture
def stops_soon(monkeypatch, clean_seats):
    """곧 시간 제한으로 멈추는 엔진. 제한은 회차를 연 뒤에 바꿔도 이미 연 회차에는 그대로"""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")


def test_stopped_show_can_still_be_sent_by_hand(sample_cues, stops_soon):
    """시간 제한으로 멈춘 뒤에도 그 화면은 손으로 계속 보낼 수 있다. 예전에는 회차와 함께 대본을 놓아서 대본 줄이 '모르는 줄'로 안 나갔고,
    끊겼다 다시 붙으면 직접 쓴 자막도 안 나갔다: 멈춘 화면은 session.start 를 다시 보내지 않는다. 인사의 client_id 로 알아본다 (12/24)."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as old, client.websocket_connect("/ws") as new:   # old 는 끊긴 줄 엔진이 모르는 연결
            old.send_json(start_text("가", client_id="page-1"))
            assert wait_for(old, "engine.error")["during"] == "limit"
            assert send_by_hand(old, line.id) == BY_HAND
            old.send_json({"type": "cue.send", "cue_id": line.id})
            done(old)
            shown = srv.audience.current
            new.send_json({"type": "link.hello", "client_id": "page-1"})
            wait_for(new, "link.ping")
            assert srv.audience.current == shown and not srv._live and not srv._seats      # 관객 자막은 그대로, 회차는 다시 안 열림
            assert send_by_hand(new, line.id) == BY_HAND
        with client.websocket_connect("/ws") as again:                                     # 둘 다 끊긴 뒤에 붙어도
            again.send_json({"type": "link.hello", "client_id": "page-1"})
            assert send_by_hand(again, line.id) == BY_HAND
            again.send_json({"type": "session.end", "show_id": "가", "client_id": "page-1", "n": 9})
            assert ack_of(again, 9) == {"sent": True} and srv.audience.current["kind"] == "end"
            assert [why for why, *_ in send_by_hand(again, line.id)] == ["no-session"] * 3   # 끝낸 뒤에는 안 나감


def test_stuck_connection_does_not_get_the_stopped_show_back(sample_cues, stops_soon):
    """멈춘 화면이 두 번 다시 붙었고, 먼저 붙은 연결은 전달이 멈춘 채 버려졌음. 거기 갇혀 있던 인사와 송출이 늦게 닿아도 버린다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(start_text("가", client_id="page-1"))
            assert wait_for(ws, "engine.error")["during"] == "limit"
        with client.websocket_connect("/ws") as stuck, client.websocket_connect("/ws") as new:
            new.send_json({"type": "link.hello", "client_id": "page-1"})
            new.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
            assert ack_of(new, 1) == {"sent": True}
            shown = srv.audience.current
            for msg in ({"type": "link.hello", "client_id": "page-1"}, {"type": "subtitle.send", "text": "지난 말", "source": "manual"}):
                stuck.send_json(msg)
            assert close_code(stuck) == srv.CLOSE_TAKEN and srv.audience.current == shown
            assert send_by_hand(new, line.id) == BY_HAND


def moved_to(ws, cue_id: int):
    """위치 맞추기를 보내고 엔진이 돌려준 위치 (아무것도 안 돌려주면 None)."""
    ws.send_json({"type": "position.set", "cue_id": cue_id})
    ws.send_json({"type": "cue.send", "cue_id": None, "n": 77})      # 답이 꼭 오는 것을 뒤에 보내 처리가 끝난 것을 앎
    while (got := ws.receive_json()).get("n") != 77:
        if got["type"] == "position.update":
            assert (got["confidence"], got["transcript"]) == (1.0, "")
            assert ack_of(ws, 77)["sent"] is False
            return got["cue_id"]


def test_stopped_show_can_still_be_moved_by_its_owner(sample_cues, stops_soon):
    """멈춘 뒤에도 대본 목록에서 줄을 옮길 수 있다. 화면은 엔진이 돌려준 위치로만 옮겨서, 전에는 멈춘 자리부터 한 줄씩 다 보내야 했음 (QA 12/24)."""
    spoken = [c.id for c in sample_cues if c.type in ("dialogue", "lyric")]
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as other:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(start_text("가", client_id="page-1"))
            assert wait_for(ws, "engine.error")["during"] == "limit"
            before = srv.audience.current
            assert [moved_to(ws, i) for i in (spoken[4], spoken[0], 9999)] == [spoken[4], spoken[0], None]
            assert srv.audience.current == before and not srv._live and not srv._seats     # 송출이 아니고, 회차도 음성인식도 안 켜짐
            other.send_json({"type": "link.hello", "client_id": "page-2"})
            assert moved_to(other, spoken[4]) is None                                      # 다른 화면은 못 옮김
        with client.websocket_connect("/ws") as ws:                                        # 끊겼다 다시 붙어도
            ws.send_json({"type": "link.hello", "client_id": "page-1"})
            assert moved_to(ws, spoken[4]) == spoken[4]
            other.send_json(start_text("나", client_id="page-2"))
            wait_for(other, "input.status")
            assert moved_to(ws, spoken[4]) is None                                         # 그사이 다른 사람이 회차를 열었으면 그 사람 것
            other.send_json({"type": "session.end", "show_id": "나", "client_id": "page-2", "n": 1})
            assert ack_of(other, 1) == {"sent": True} and moved_to(other, spoken[4]) is None   # 끝낸 뒤에도


def test_stopped_show_moves_to_the_same_lines_as_a_running_one(sample_cues, stops_soon, monkeypatch):
    """음향 · 안내 줄을 눌렀을 때 가는 곳도 공연 중과 멈춘 뒤가 같다 (추적기가 정하는 대로)."""
    def moves(ws) -> list:
        return [moved_to(ws, c.id) for c in sample_cues]

    assert {c.type for c in sample_cues} - {"dialogue", "lyric"}      # 추적하지 않는 줄이 있는 대본
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0")
        ws.send_json(start_text("가", client_id="page-1"))
        wait_for(ws, "input.status")
        running = moves(ws)
        assert srv._live
        monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")
        ws.send_json(start_text("가", client_id="page-1"))
        assert wait_for(ws, "engine.error")["during"] == "limit"
        assert not srv._live and moves(ws) == running


def other_show(resume: bool = True) -> dict:
    """'다른 공연'을 여는 메시지. 큐 번호는 예시 대본과 같고 글은 다름"""
    lines = "\n".join(f"{i},{i},dialogue,,다른 대본의 {i}번 줄" for i in range(101, 108))
    more = {"resume": True, "resume_cue_id": None} if resume else {}
    return start_text("나", client_id="page-1", cue_csv="id,order,type,speaker,text\n" + lines, **more)


def test_new_show_after_a_stopped_one_does_not_air_the_old_script(sample_cues, stops_soon):
    """멈춘 공연을 끝내고 다른 대본으로 시작한 순간 전달이 멈춤: 종료와 시작은 안 닿고, 다시 붙은 화면은 새 공연의 이어 열기를 보낸다.
    엔진이 앞 공연을 쥐고 있어서 앞 대본의 줄이 나가고 답은 '나감'이었음 (12/24 재점검 낮음 14)."""
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(start_text("가", client_id="page-1"))
            assert wait_for(ws, "engine.error")["during"] == "limit"
            ws.send_json({"type": "cue.send", "cue_id": 103, "n": 1})
            assert ack_of(ws, 1) == {"sent": True} and srv.audience.current["show_id"] == "가"
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "link.hello", "client_id": "page-1"})
            ws.send_json(other_show())
            assert wait_for(ws, "input.status", "engine.error")["type"] == "input.status"   # 새 공연이라 지난 마감에 안 걸림
            assert srv.audience.current["kind"] == "none" and srv.audience.current["show_id"] == "나"
            ws.send_json({"type": "cue.send", "cue_id": 103, "n": 2})
            assert ack_of(ws, 2) == {"sent": True}
            assert "다른 대본의 103번 줄" in json.dumps(srv.audience.current, ensure_ascii=False) and srv.audience.current["show_id"] == "나"
            assert wait_for(ws, "engine.error")["during"] == "limit"                         # 새 공연도 제한 시간이 지나면 멈춤


def test_new_show_refused_after_a_stopped_one_ends_the_old_screen(sample_cues, stops_soon, monkeypatch):
    """그 새 공연을 못 열어도 앞 대본의 줄은 안 나가고, 관객 화면은 종료가 닿은 때와 같다. 자리가 나면 새 공연이 열린다."""
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("가", client_id="page-1"))
        assert wait_for(ws, "engine.error")["during"] == "limit"
        monkeypatch.setattr(srv, "_live", {"다른 회차"})                # 자리가 없음 (HELPER_MAX_SESSIONS=1)
        ws.send_json(other_show())
        assert wait_for(ws, "engine.error").get("busy")
        assert srv.audience.current["kind"] == "end" and srv.audience.current["show_id"] == "가"
        assert [why for why, *_ in send_by_hand(ws, 103)] == ["no-session"] * 3
        monkeypatch.setattr(srv, "_live", set())
        ws.send_json(other_show())
        assert wait_for(ws, "input.status", "engine.error")["type"] == "input.status"
        ws.send_json({"type": "cue.send", "cue_id": 103, "n": 9})
        assert ack_of(ws, 9) == {"sent": True} and srv.audience.current["show_id"] == "나"


def test_resuming_the_same_show_after_the_limit_never_restarts_it(sample_cues, stops_soon):
    """같은 공연의 이어 열기는 전과 같다: 제한이 지났으면 몇 번을 다시 붙어도 거절하고(음성인식이 다시 켜지지 않음), 손으로는 계속 보낸다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    show = start_text("가", client_id="page-1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json(show)
            assert wait_for(ws, "engine.error")["during"] == "limit"
        time.sleep(0.05)                                             # 타이머는 마감보다 몇 ms 먼저 울릴 수 있음
        for _ in range(3):
            with client.websocket_connect("/ws") as ws:
                ws.send_json({"type": "link.hello", "client_id": "page-1"})
                ws.send_json({**show, "resume": True, "resume_cue_id": line.id})
                assert wait_for(ws, "engine.error", "input.status").get("during") == "limit" and not srv._live
                assert send_by_hand(ws, line.id) == BY_HAND


@pytest.mark.parametrize("hello", [{}, {"client_id": "page-2"}, {"client_id": ""}, {"client_id": 7}, {"client_id": ["page-1"]}, {"client_id": None}],
                         ids=["예전 화면", "다른 화면", "빈 글자", "숫자", "목록", "없음"])
def test_only_the_same_page_gets_the_stopped_show_back(sample_cues, stops_soon, hello):
    """멈춘 회차를 되찾는 것은 같은 client_id 뿐이다 (거절된 사람이 관객 화면을 바꾸던 버그가 다시 열리지 않게)."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        a.send_json(start_text("가", client_id="page-1"))
        assert wait_for(a, "engine.error")["during"] == "limit"
        a.send_json({"type": "cue.send", "cue_id": line.id})
        done(a)
        shown = srv.audience.current
        b.send_json({"type": "link.hello", **hello})
        assert [why for why, *_ in send_by_hand(b, line.id)] == ["no-session"] * 3
        b.send_json({"type": "session.end", "show_id": "나", "n": 9})
        assert ack_of(b, 9) == {"sent": False, "why": "no-session"} and srv.audience.current == shown


def test_stopped_show_is_not_given_back_after_someone_else_opened(sample_cues, monkeypatch, stops_soon):
    """멈춘 사이 다른 사람이 회차를 열었으면(끝낸 뒤라도) 되돌리지 않는다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        a.send_json(start_text("가", client_id="page-1"))
        assert wait_for(a, "engine.error")["during"] == "limit"
        monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0")
        b.send_json(start_text("나", client_id="page-2"))
        wait_for(b, "input.status")
        b.send_json({"type": "cue.send", "cue_id": line.id})
        done(b)
        shown = srv.audience.current
        for ended in (False, True):
            if ended:
                b.send_json({"type": "session.end", "show_id": "나"})
                done(b)
                shown = srv.audience.current
            with client.websocket_connect("/ws") as new:
                new.send_json({"type": "link.hello", "client_id": "page-1"})
                assert [why for why, *_ in send_by_hand(new, line.id)] == ["no-session"] * 3
            assert srv.audience.current == shown


def test_notice_does_not_promise_sending_by_hand_when_it_would_not_go_out(monkeypatch, clean_seats):
    """두 회차가 열리는 설정에서 나중에 연 사람이 있으면, 먼저 연 화면은 멈춘 뒤 관객 화면을 못 바꾼다. 안내에도 적지 않는다."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "2")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.6")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
        a.send_json(start_text("가", client_id="page-1"))
        wait_for(a, "input.status")
        b.send_json(start_text("나", client_id="page-2"))
        assert "손으로" not in wait_for(a, "engine.error")["message"]
        assert "손으로 보낼 수" in wait_for(b, "engine.error")["message"]


def test_hello_does_not_take_over_a_running_session(sample_cues, monkeypatch, clean_seats):
    """회차가 아직 돌고 있으면(엔진이 끊긴 줄 모름) 인사만으로는 넘겨받지 않는다. 넘겨받기는 지금처럼 session.start 가 한다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as old, client.websocket_connect("/ws") as new:
        old.send_json(start_text("가", client_id="page-1"))
        wait_for(old, "input.status")
        new.send_json({"type": "link.hello", "client_id": "page-1"})
        assert [why for why, *_ in send_by_hand(new, line.id)] == ["no-session"] * 3 and len(srv._live) == 1
        new.send_json(start_text("가", client_id="page-1", resume=True, resume_cue_id=line.id))
        assert close_code(old) == srv.CLOSE_TAKEN
        assert send_by_hand(new, line.id) == BY_HAND


def test_resume_refused_by_the_limit_keeps_sending_under_the_same_show(sample_cues, stops_soon):
    """끊긴 사이에 제한이 지나 이어 열기가 거절돼도 손으로 보낼 수 있다 (인사에 client_id 가 없는 예전 화면도)."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a:
            a.send_json(start_text("가", client_id="page-1"))
            wait_for(a, "input.status")
        time.sleep(0.4)
        with client.websocket_connect("/ws") as b:
            b.send_json({"type": "link.hello"})
            b.send_json(start_text("가", client_id="page-1", resume=True, resume_cue_id=line.id))
            stopped = wait_for(b, "engine.error")
            assert stopped["during"] == "limit" and "손으로 보낼 수" in stopped["message"] and not srv._live
            assert send_by_hand(b, line.id) == BY_HAND


def test_two_running_sessions_can_both_send(sample_cues, monkeypatch, clean_seats):
    """동시에 두 회차가 열리는 설정이면 둘 다 지금처럼 보낼 수 있다 (먼저 연 쪽이 막히지 않음)."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "2")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(start_text("b", client_id="page-2"))
            wait_for(b, "input.status")
            for ws, name in ((a, "a"), (b, "b"), (a, "a")):
                ws.send_json({"type": "cue.send", "cue_id": line.id})
                ws.send_json({"type": "position.set", "cue_id": line.id})
                wait_for(ws, "position.update")
                assert srv.audience.current["kind"] == "line" and srv.audience.current["show_id"] == name


# ── 버린 옛 연결에 갇혀 있던 것이 늦게 닿음: 나중에 붙은 연결이 이긴다 ──

LATE_START = start_text("늦음", client_id="page-1")


@pytest.mark.parametrize("late", [LATE_START, {**LATE_START, "resume": True, "resume_cue_id": 103}], ids=["시작 버튼", "이어 열기"])
@pytest.mark.parametrize("ended", [False, True], ids=["회차 중", "끝낸 뒤"])
def test_start_stuck_in_an_abandoned_connection_does_not_steal_the_session(sample_cues, monkeypatch, clean_seats, late, ended):
    """session.start 를 보낸 순간 전달이 멈추면 화면은 그 연결을 버리고 새로 붙어 이어 연다. 그 뒤에 갇혀 있던 session.start 가 닿아도 지금
    쓰는 회차를 빼앗지 않고, 관객 화면도 그대로다. 새 연결이 회차를 끝낸 뒤에 닿아도 다시 열지 않는다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as old, client.websocket_connect("/ws") as new:
        new.send_json(start_text("가", client_id="page-1", resume=True))
        wait_for(new, "input.status")
        new.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
        assert ack_of(new, 1) == {"sent": True}
        if ended:
            new.send_json({"type": "session.end", "show_id": "가", "client_id": "page-1", "n": 2})
            assert ack_of(new, 2) == {"sent": True}
        shown = srv.audience.current
        old.send_json(late)
        assert close_code(old) == srv.CLOSE_TAKEN
        assert srv.audience.current == shown and len(srv._live) == (0 if ended else 1)
        if not ended:
            new.send_json({"type": "position.set", "cue_id": line.id})
            assert wait_for(new, "position.update")["cue_id"] == line.id
    assert not srv._newest and not srv._connected


@pytest.mark.parametrize("late", [{"type": "session.end", "show_id": "가", "client_id": "page-1"}, {"type": "session.end", "show_id": "가"},
                                  {"type": "cue.send", "cue_id": 103}, {"type": "subtitle.send", "text": "지난 말", "source": "manual"}, {"type": "screen.clear"}],
                         ids=["종료", "번호 없는 종료", "대본 줄", "직접 쓰기", "비우기"])
def test_what_is_stuck_in_an_abandoned_connection_does_not_touch_the_new_session(sample_cues, monkeypatch, clean_seats, late):
    """시간 제한으로 멈춘 옛 연결에 갇혀 있던 종료 · 송출이, 같은 화면이 새 연결로 회차를 연 뒤에 닿는 경우. 새 회차와 관객 화면은 그대로다."""
    line = next(c for c in sample_cues if c.type == "dialogue" and c.id != 103)
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as old:
        old.send_json(start_text("가", client_id="page-1"))
        assert wait_for(old, "engine.error")["during"] == "limit"
        monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "60")
        with client.websocket_connect("/ws") as new:
            new.send_json(start_text("나", client_id="page-1"))
            wait_for(new, "input.status")
            new.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
            assert ack_of(new, 1) == {"sent": True}
            shown = srv.audience.current
            old.send_json(late)
            assert close_code(old) == srv.CLOSE_TAKEN
            assert srv.audience.current == shown and len(srv._live) == 1 and "page-1" in srv._deadlines
            new.send_json({"type": "screen.clear", "n": 2})
            assert ack_of(new, 2) == {"sent": True}


def test_later_connection_always_wins(monkeypatch, clean_seats):
    """멀쩡한 넘겨받기는 그대로: 붙은 차례대로 넘겨받고, 거절된 뒤 같은 연결로 다시 시도해도 열린다. 다른 화면과는 상관없다."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as other, client.websocket_connect("/ws") as b, \
                client.websocket_connect("/ws") as c:
            other.send_json(start_text("남", client_id="page-2"))
            wait_for(other, "input.status")
            for ws in (a, a):
                ws.send_json(start_text(client_id="page-1", resume=True))
                assert wait_for(ws, "engine.error")["busy"] is True
            other.send_json({"type": "session.end", "show_id": "남", "client_id": "page-2"})
            done(other)
            for before, ws in ((None, a), (a, b), (b, c)):
                ws.send_json(start_text(client_id="page-1", resume=True))
                wait_for(ws, "input.status")
                assert before is None or close_code(before) == srv.CLOSE_TAKEN
                assert len(srv._live) == 1
            c.send_json({"type": "session.end", "show_id": "t", "client_id": "page-1"})
            done(c)
            other.send_json(start_text("남", client_id="page-2"))     # 먼저 붙은 연결이라도 다른 화면이면 열린다
            wait_for(other, "input.status")
    assert not srv._newest


# ── 멈춘 연결 알아채기: link.hello 를 보낸 화면에만 1초마다 link.ping ──

def test_ping_only_after_hello(monkeypatch, clean_seats):
    """link.hello 를 보낸 화면에는 회차가 없을 때(시작 화면)도 1초마다 link.ping 이 온다. t 는 엔진 시계(ms)로 늘어난다.
    보내지 않은 쪽(예전 화면 · 평가 도구)에는 지금처럼 아무것도 더 안 온다."""
    monkeypatch.setattr(srv, "PING_SEC", 0.1)
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as old, client.websocket_connect("/ws") as new:
            new.send_json({"type": "link.hello"})
            new.send_json({"type": "link.hello"})                    # 두 번 보내도 한 벌만
            began = time.monotonic()
            pings = [new.receive_json() for _ in range(6)]
            assert all(m["type"] == "link.ping" and isinstance(m["t"], int) for m in pings)
            assert [m["t"] for m in pings] == sorted({m["t"] for m in pings})
            assert time.monotonic() - began > 0.4
            old.send_json(start_text("a"))
            assert {old.receive_json()["type"] for _ in range(3)} == {"input.status"}
            old.send_json({"type": "session.end", "show_id": "a"})


def test_ping_keeps_coming_while_a_session_is_being_opened(monkeypatch, clean_seats):
    """회차를 여는 동안(음성인식 준비에 몇 초 걸릴 수 있음)에는 input.status 가 없다. 그때도 link.ping 은 온다
    (화면이 멀쩡한 연결을 멈춘 것으로 보고 끊지 않게)."""
    monkeypatch.setattr(srv, "PING_SEC", 0.05)
    opened = srv.start_session

    def slow(msg, emit):
        time.sleep(0.5)
        return opened(msg, emit)

    monkeypatch.setattr(srv, "start_session", slow)
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "link.hello"})
        ws.send_json(start_text("a"))
        before = 0
        while ws.receive_json()["type"] != "input.status":
            before += 1
        assert before >= 5
        ws.send_json({"type": "session.end", "show_id": "a"})


# ── 송출 답(send.ack)과 늦게 닿은 송출 버리기 ──

def ack_of(ws, n: int) -> dict:
    msg = wait_for(ws, "send.ack")
    assert msg["n"] == n
    return {k: v for k, v in msg.items() if k not in ("type", "n")}


def test_every_send_is_answered_after_it_went_out(sample_cues, monkeypatch, clean_seats):
    """번호(n)가 붙은 송출에는 관객 화면으로 내보낸 뒤 답한다. 번호가 없으면(예전 화면) 지금처럼 내보내기만 한다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "link.hello"})
        seen = wait_for(ws, "link.ping")["t"]
        ws.send_json(start_text("a", client_id="page-1"))
        for n, (msg, kind) in enumerate([({"type": "cue.send", "cue_id": line.id}, "line"), ({"type": "screen.clear"}, "blank"),
                                         ({"type": "subtitle.send", "text": "잠깐만요", "source": "manual"}, "line")], start=1):
            ws.send_json({**msg, "n": n, "seen": seen})
            assert ack_of(ws, n) == {"sent": True}
            assert srv.audience.current["kind"] == kind
        ws.send_json({"type": "cue.send", "cue_id": line.id})       # 예전 화면
        ws.send_json({"type": "cue.send", "cue_id": line.id, "n": 4})   # 신호를 아직 못 받은 화면: 늦었는지 모르니 내보냄
        assert ack_of(ws, 4) == {"sent": True}
        ws.send_json({"type": "session.end", "show_id": "a", "n": 5})
        assert ack_of(ws, 5) == {"sent": True} and srv.audience.current["kind"] == "end"


def test_late_send_is_dropped(sample_cues, monkeypatch, clean_seats, tmp_path):
    """전달이 멈췄다 풀리면 그동안 누른 송출이 한꺼번에 닿는다. 화면이 붙인 '마지막으로 받은 신호'(seen)가 오래됐으면 버리고
    안 나갔다고 답한다 (지난 자막이 뒤늦게 뜨지 않게, QA 12/23). 새 연결이 아직 안 와서 회차가 살아 있어도 버린다."""
    line, later = [c for c in sample_cues if c.type == "dialogue"][:2]
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("늦음", client_id="page-1"))
        ws.send_json({"type": "cue.send", "cue_id": line.id, "n": 1, "seen": srv.now_ms()})
        assert ack_of(ws, 1) == {"sent": True}
        shown = srv.audience.current
        old = srv.now_ms() - int(srv.LATE_SEC * 1000) - 50
        for n, msg in enumerate([{"type": "cue.send", "cue_id": later.id}, {"type": "screen.clear"},
                                 {"type": "subtitle.send", "text": "지난 말", "source": "manual"}], start=2):
            ws.send_json({**msg, "n": n, "seen": old})
            assert ack_of(ws, n) == {"sent": False, "why": "late"}
        assert srv.audience.current == shown
        ws.send_json({"type": "cue.send", "cue_id": later.id, "n": 5, "seen": srv.now_ms() - 2500})   # 2 ~ 3초 흔들림은 나감
        assert ack_of(ws, 5) == {"sent": True}
        ws.send_json({"type": "session.end", "show_id": "늦음", "n": 6, "seen": old})                 # 회차 종료는 늦어도 한다
        assert ack_of(ws, 6) == {"sent": True} and srv.audience.current["kind"] == "end"
    [path] = list(tmp_path.glob("*_늦음.jsonl"))
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [(r["what"], r["why"]) for r in rows if r["kind"] == "unsent"] == [
        ("cue.send", "late"), ("screen.clear", "late"), ("subtitle.send", "late")]
    assert [r["cue"] for r in rows if r["kind"] == "send"] == [line.id, later.id]      # 버린 것은 보낸 것으로 안 남음


def test_resent_before_the_answer_goes_out_once(sample_cues, monkeypatch, clean_seats, tmp_path):
    """전달이 3초쯤 멈췄다 풀리면 처음 보낸 것과 답을 못 봐서 다시 보낸 것이 같이 닿는다. 송출 신호는 한 번만 보내고 둘 다 나갔다고 답한다."""
    line, later = [c for c in sample_cues if c.type == "dialogue"][:2]
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("두번", client_id="page-1"))
        n = 0

        def send(msg: dict, seen: int):
            nonlocal n
            n += 1
            ws.send_json({**msg, "n": n, "seen": seen})
            assert ack_of(ws, n) == {"sent": True}

        cue, next_cue = ({"type": "cue.send", "cue_id": c.id} for c in (line, later))
        note = {"type": "subtitle.send", "text": "잠깐만요", "source": "manual"}
        before = srv.now_ms() - 3000
        send(cue, before)
        send(cue, before + 500)                                     # 답을 못 보고 다시 보냄
        send(cue, before - int(srv.LATE_SEC * 1000))                # 늦게 닿았어도 이미 나간 것
        send(cue, srv.now_ms() + 1)                                 # 답을 본 뒤 일부러 또 누름
        send(note, before)
        send(note, before)
        send(cue, before)                                           # 사이에 다른 자막이 있었음
        send({"type": "screen.clear"}, before)
        send(cue, before)                                           # 사이에 화면을 비웠음
        send(next_cue, before)
        ws.send_json({"type": "session.end", "show_id": "두번"})
    [path] = list(tmp_path.glob("*_두번.jsonl"))
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [r["cue"] for r in rows if r["kind"] == "send"] == [line.id] * 4 + [later.id]
    assert len([r for r in rows if r["kind"] == "signal" and r["signal"] == "index"]) == 5


def test_same_line_in_a_new_session_goes_out_again(sample_cues, clean_seats):
    """같은 연결에서 회차를 새로 열고 바로 같은 줄을 보내면, 앞 회차에서 이미 내보낸 것으로 보지 않고 내보낸다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        seen = srv.now_ms()                                        # 두 번 다 첫 송출보다 앞선 신호까지만 받은 것으로
        for n in (1, 2):
            ws.send_json(start_text("가", client_id="page-1"))
            ws.send_json({"type": "cue.send", "cue_id": line.id, "n": n, "seen": seen})
            assert ack_of(ws, n) == {"sent": True} and srv.audience.current["kind"] == "line"


def test_sends_on_a_taken_over_connection_are_dropped(sample_cues, monkeypatch, clean_seats):
    """새 연결이 회차를 넘겨받은 뒤 예전 연결로 늦게 닿은 송출 · 회차 종료는 관객에게 안 나간다 (값이 안 붙은 예전 화면 것도)."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(start_text("a", client_id="page-1", resume=True, resume_cue_id=lines[1].id))
            wait_for(b, "position.update")
            b.send_json({"type": "cue.send", "cue_id": lines[1].id, "n": 1})
            assert ack_of(b, 1) == {"sent": True}
            shown = srv.audience.current
            for msg in ({"type": "cue.send", "cue_id": lines[0].id}, {"type": "screen.clear"},
                        {"type": "subtitle.send", "text": "지난 말", "source": "manual"}, {"type": "session.end", "show_id": "a"}):
                a.send_json(msg)
            assert close_code(a) == srv.CLOSE_TAKEN
            done(b)                                                  # 이 회차 말고 다른 것을 열려다 실패시켜 앞의 것이 처리되길 기다림
            assert srv.audience.current == shown


def test_unknown_cue_sends_no_signal(sample_cues, monkeypatch, clean_seats):
    """대본에 없는 줄은 송출 신호도 보내지 않는다. 답은 '안 나감'인데 신호만 나가면 자막 화면과 관객 휴대폰이 달라진다 (12/24)."""
    from engine.output import LogChannel

    channel = LogChannel()
    monkeypatch.setattr(srv, "make_channel", lambda: channel)
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("a"))
        for n, cue in enumerate([99999, "다음", None, line.id], start=1):
            ws.send_json({"type": "cue.send", "cue_id": cue, "n": n})
            assert ack_of(ws, n)["sent"] == (cue == line.id)
        assert [s.subtitle_idx for s in channel.sent] == [line.id]


def test_unsent_reasons(sample_cues, monkeypatch, clean_seats):
    """안 나간 까닭: 이 화면이 연 회차가 없음 / 모르는 큐 / 송출 채널 실패."""
    class Broken:
        def send(self, signal):
            raise ConnectionError("채널 끊김")

    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
            assert ack_of(ws, 1) == {"sent": False, "why": "no-session"}
            ws.send_json({"type": "session.end", "show_id": "a", "n": 2})
            assert ack_of(ws, 2) == {"sent": False, "why": "no-session"}
            ws.send_json(start_text("a"))
            for n, cue in enumerate([99999, "다음", None], start=3):
                ws.send_json({"type": "cue.send", "cue_id": cue, "n": n})
                assert ack_of(ws, n) == {"sent": False, "why": "no-cue"}
            ws.send_json({"type": "subtitle.send", "text": "  ", "source": "manual", "n": 6})
            assert ack_of(ws, 6) == {"sent": False, "why": "empty"}
            ws.send_json({"type": "session.end", "show_id": "a"})
        monkeypatch.setattr(srv, "make_channel", lambda: Broken())
        with client.websocket_connect("/ws") as ws:
            ws.send_json(start_text("a"))
            ws.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
            assert ack_of(ws, 1) == {"sent": False, "why": "channel"}
            ws.send_json({"type": "session.end", "show_id": "a"})


# ── 끊긴 동안 누른 '회차 종료' ──

def test_end_pressed_while_disconnected_reaches_the_audience_later(sample_cues, monkeypatch, clean_seats):
    """끊긴 동안 '회차 종료'를 누르면 화면이 다시 붙은 뒤 새 연결로 session.end 를 보낸다 (client_id 로 누구의 회차인지 앎).
    엔진이 예전 연결이 끊긴 줄 아직 몰라도 그 회차를 멈추고 관객 화면을 '끝'으로 바꾼다 (QA 12/23)."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "600")
    end = {"type": "session.end", "show_id": "a", "client_id": "page-1", "n": 7}
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
            b.send_json(end)
            assert ack_of(b, 7) == {"sent": True}
            assert srv.audience.current["kind"] == "end" and srv.audience.current["show_id"] == "a"
            assert close_code(a) == srv.CLOSE_TAKEN
            assert not srv._live and not srv._seats and not srv._deadlines
            b.send_json(start_text("b", client_id="page-1"))           # 같은 연결로 다음 회차를 열 수 있다
            wait_for(b, "input.status")
            assert srv.audience.current["kind"] == "none" and srv.audience.current["show_id"] == "b"


def test_end_after_the_engine_already_closed_the_old_connection(sample_cues, monkeypatch, clean_seats):
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
        with client.websocket_connect("/ws") as b:
            b.send_json({"type": "session.end", "show_id": "a", "client_id": "page-1", "n": 1})
            assert ack_of(b, 1) == {"sent": True} and srv.audience.current["kind"] == "end"


def test_late_end_does_not_end_someone_elses_show(sample_cues, monkeypatch, clean_seats):
    """그사이 다른 사람이 회차를 열었으면 뒤늦은 session.end 는 그 사람의 관객 화면을 건드리지 않는다."""
    line = next(c for c in sample_cues if c.type == "dialogue")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a:
            a.send_json(start_text("a", client_id="page-1"))
            wait_for(a, "input.status")
        with client.websocket_connect("/ws") as other, client.websocket_connect("/ws") as b:
            other.send_json(start_text("other", client_id="page-2"))
            other.send_json({"type": "cue.send", "cue_id": line.id, "n": 1})
            assert ack_of(other, 1) == {"sent": True}
            shown = srv.audience.current
            b.send_json({"type": "session.end", "show_id": "a", "client_id": "page-1", "n": 1})
            assert ack_of(b, 1) == {"sent": False, "why": "no-session"}
            assert srv.audience.current == shown and len(srv._live) == 1
            other.send_json({"type": "session.end", "show_id": "other"})


# ── 틀린 접속 코드 · 틀린 모양의 메시지 ──

def test_korean_access_code_is_denied_not_crashed(monkeypatch):
    """접속 코드를 한글 상태로 잘못 침 → 틀린 코드로 닫혀야(4401) 화면이 '접속 코드가 맞지 않음'을 띄운다.
    예전에는 비교하다 오류가 나서 1006 으로 닫혔고, 화면은 까닭 없이 다시 연결만 되풀이했다."""
    monkeypatch.setenv("HELPER_ACCESS_CODE", "abc")
    with TestClient(srv.app) as client:
        for code in ("ㅁㅠㅊ", "abd", ""):
            with client.websocket_connect(f"/ws?code={code}") as ws:
                assert close_code(ws) == 4401
        monkeypatch.setenv("HELPER_ACCESS_CODE", "공연코드")
        with client.websocket_connect("/ws?code=공연코드") as ws:
            done(ws)


@pytest.mark.parametrize("raw", [
    '{"type": "없는 종류"}', "글자", "[]", '"글자"', "3", "null", "", "1" * 5000, "[" * 100000,
    '{"type": "position.set", "cue_id": 1e999}', '{"type": "cue.send", "cue_id": 1e999}', '{"type": "cue.send", "cue_id": ' + "9" * 400 + "}",
    '{"type": "deviation.dismiss", "since": -1e999}', '{"type": "settings.update", "kind": 1, "self": 2}', '{"type": ["cue.send"]}',
    '{"type": "session.start", "cue_file": 3, "input": "text"}', '{"type": "session.start", "input": ["text"]}'], ids=lambda raw: raw[:50])
def test_malformed_message_does_not_kill_the_session(raw, monkeypatch, clean_seats):
    """틀린 메시지 하나는 무시하고 회차는 이어진다 (회차를 여는 메시지가 틀렸으면 못 연 까닭을 알린다)."""
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("a"))
        wait_for(ws, "input.status")
        ws.send_text(raw)
        if "session.start" in raw:
            assert wait_for(ws, "engine.error")["during"] == "session.start"
            ws.send_json(start_text("a"))
        ws.send_json({"type": "screen.clear", "n": 9})
        assert ack_of(ws, 9) == {"sent": True}


# ── 로그 · 관객에게 가는 글자의 크기 ──

def test_messages_cannot_forge_or_flood_the_log(monkeypatch, clean_seats, caplog):
    """화면이 보낸 값에 줄바꿈이 있어도 로그에 새 줄이 생기지 않고, 긴 값은 앞부분만 적힌다."""
    fake = "\n12:00:00 helper.server 가짜 줄 " + "x" * 5000
    with caplog.at_level("INFO", "helper.server"), TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text("a" + fake, resume=True, resume_cue_id=fake))
        wait_for(ws, "input.status")
        for i, msg in enumerate(({"type": "subtitle.send", "text": "a" + fake, "source": fake}, {"type": "cue.send", "cue_id": fake},
                                 {"type": "position.set", "cue_id": fake}, {"type": "deviation.dismiss", "since": fake},
                                 {"type": "settings.update", "x": fake}, {"type": fake}, [fake], {"type": "session.start", "input": fake},
                                 {"type": "session.end", "show_id": fake}, {"type": "screen.clear", "n": 1})):
            ws.send_json(msg)
        ack_of(ws, 1)
    lines = [r.getMessage() for r in caplog.records]
    assert sum("가짜 줄" in line for line in lines) >= 9                     # 적히긴 하되
    assert all("\n" not in line and len(line) < 700 for line in lines)


def test_long_typed_line_is_cut(sample_cues, monkeypatch, clean_seats):
    """대사 입력은 한 번에 1,000글자까지만 본다. 예전에는 긴 글을 붙여 넣으면 맞춰 보는 동안 관객 화면까지 멈췄음 (12/24)."""
    line = next(c for c in sample_cues if c.type == "dialogue").text
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_text())
        wait_for(ws, "input.status")
        ws.send_json({"type": "test.say", "text": (line + " ") * 5000})
        assert len(wait_for(ws, "position.update")["transcript"]) <= srv.TYPED_MAX


def test_long_subtitle_and_show_name_are_cut(monkeypatch, clean_seats):
    """임시 자막은 1,000글자까지만 관객에게 간다 (예전에는 30만 글자도 그대로 감). 공연 이름이 글자가 아니어도 멈추지 않음."""
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone, client.websocket_connect("/ws") as ws:
        for show_id, want in (("공연" * 5000, 200), (["공연"], None)):
            ws.send_json(start_text(show_id))
            wait_for(ws, "input.status")
            ws.send_json({"type": "subtitle.send", "text": "가" * 300_000, "source": "manual", "n": 1})
            assert ack_of(ws, 1) == {"sent": True}
            while (msg := phone.receive_json())["kind"] != "line":
                pass
            assert msg["text"] == "가" * srv.SUBTITLE_MAX and (msg["show_id"] and len(msg["show_id"])) == want
