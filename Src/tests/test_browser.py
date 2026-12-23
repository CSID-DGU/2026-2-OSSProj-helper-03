"""브라우저 소리 입력과 인터넷 서버 설정 (접속 코드, 입력 제한, 시간 제한, 동시 회차 수)."""
import threading
import time

import numpy as np
import pytest
from conftest import SAMPLE_CSV, FakeSTT
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import server.main as srv
from engine.audio_input import SR, PushSource, to_pcm16


def pcm(sec: float, value: float = 0.0) -> bytes:
    """브라우저가 보내는 것과 같은 16kHz 모노 PCM16."""
    return to_pcm16(np.full(int(round(sec * SR)), value, dtype="float32"))


def receive_until(ws, done, limit: int = 200) -> list[dict]:
    """done(받은 메시지 목록)이 참이 될 때까지 받는다. input.status 가 1초마다 오므로 오래 막히지 않는다."""
    got = []
    while len(got) < limit and not done(got):
        got.append(ws.receive_json())
    return got


def start_msg(show_id="t", **kw) -> dict:
    return {"type": "session.start", "show_id": show_id, "cue_file": "sample_cues.csv", **kw}


def test_push_source_feed():
    src = PushSource()
    th = threading.Thread(target=src.run)
    th.start()
    for _ in range(10):
        src.feed(pcm(0.1, 0.5))
    src.feed(b"\x01")                                         # 반 샘플은 버림
    deadline = time.time() + 2
    while time.time() < deadline and src.pos < 1.0:
        time.sleep(0.01)
    seg = src.segment(0, 1.0)
    assert len(seg) == SR and abs(float(seg.mean()) - 0.5) < 1e-3
    assert src.now_audio() == pytest.approx(1.0)
    src.stop()
    th.join(timeout=2)
    assert src.done.is_set() and src.level == 0.0
    src.feed(pcm(0.1))                                        # 끝난 뒤 온 소리는 버림
    assert src._q.empty()


def test_browser_session(sample_cues, monkeypatch):
    """브라우저가 보낸 큐 파일 내용과 소리로 회차를 돌린다 (서버 폴더의 큐 · 녹음을 찾지 않음)."""
    lines = [c for c in sample_cues if c.type == "dialogue"]
    monkeypatch.setattr(srv, "get_engine", lambda name: FakeSTT([c.text for c in lines[:3]]))
    monkeypatch.setattr(srv, "find_cue_file", lambda name: pytest.fail("서버 폴더에서 큐를 찾음"))

    got = []
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_msg(cue_file="내 대본.csv", cue_csv=SAMPLE_CSV.read_text(encoding="utf-8"), input="browser"))
        # 3초 조각을 하나씩 보내고 결과를 받은 뒤 다음 조각을 보낸다. 한꺼번에 보내면 엔진은 실시간 입력에서
        # 밀린 조각으로 보고 최신 조각만 인식한다 (pipeline._chunk_loop). 실제 브라우저는 0.1초마다 보냄
        for _ in range(3):
            for _ in range(30):
                ws.send_bytes(pcm(0.1))
            got += receive_until(ws, lambda g: any(m["type"] == "position.update" for m in g))
        ws.send_json({"type": "session.end", "show_id": "t"})

    assert [m["cue_id"] for m in got if m["type"] == "position.update"] == [c.id for c in lines[:3]]


def test_bytes_without_session_are_ignored():
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_bytes(pcm(0.1))                               # 회차 전 소리: 무시하고 연결 유지
        ws.send_json(start_msg(input="text"))
        assert receive_until(ws, lambda g: any(m["type"] == "input.status" for m in g))


def test_access_code(sample_cues, monkeypatch):
    monkeypatch.setenv("HELPER_ACCESS_CODE", "abc")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws?code=xyz") as ws:
            with pytest.raises(WebSocketDisconnect) as e:
                ws.receive_json()
            assert e.value.code == 4401
        with client.websocket_connect("/ws?code=abc") as ws:
            ws.send_json(start_msg(input="text"))
            ws.send_json({"type": "test.say", "text": sample_cues[0].text})
            got = receive_until(ws, lambda g: any(m["type"] == "position.update" for m in g))
            assert got[-1]["type"] == "position.update"


def test_too_big_cue_file_is_refused_with_a_reason(monkeypatch):
    """너무 큰 큐 파일은 회차를 열지 않고 까닭을 알려 주며, 연결은 그대로라 다른 파일로 다시 시작할 수 있음."""
    text = SAMPLE_CSV.read_text(encoding="utf-8")
    monkeypatch.setattr(srv, "CUE_CSV_MAX", len(text))
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_msg(input="text", cue_csv=text + "x"))
        assert "너무 큽니다" in receive_until(ws, lambda g: any(m["type"] == "engine.error" for m in g))[-1]["message"]
        ws.send_json(start_msg(input="text", cue_csv=text))
        assert receive_until(ws, lambda g: any(m["type"] == "input.status" for m in g))


def test_too_long_line_is_refused_with_its_number(monkeypatch):
    """한 줄이 너무 긴 대본은 몇 번 줄인지 알려 주고 열지 않음. 송출하면 그 줄이 관객 휴대폰 모두에 가서 엔진 메모리가 크게 늚 (12/24)."""
    head = "id,order,type,speaker,text\n1,1,dialogue,하나,안녕\n"
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        for speaker, size, ok in (("하나", srv.CUE_LINE_MAX - 1, False), ("하" * srv.CUE_LINE_MAX, 1, False), ("하나", srv.CUE_LINE_MAX - 2, True)):
            ws.send_json(start_msg(input="text", cue_csv=f"{head}7,2,lyric,{speaker},{'가' * size}\n"))
            got = receive_until(ws, lambda g: any(m["type"] in ("engine.error", "input.status") for m in g))
            assert ok if got[-1]["type"] == "input.status" else not ok and "#7 줄이 너무 깁니다 (1,000글자까지)" in got[-1]["message"]


def test_cue_file_is_a_name_not_a_path(monkeypatch, tmp_path):
    """cue_file 로는 데이터 폴더 안의 파일만, 이름으로만 연다. 다른 파일의 내용이 오류 글로 나가지 않음."""
    data, secret = tmp_path / "data", tmp_path / "secret.txt"
    (data / "1막").mkdir(parents=True)
    (data / "1막" / "내 대본[1].csv").write_text(SAMPLE_CSV.read_text(encoding="utf-8"), encoding="utf-8")
    (data / "폴더.csv").mkdir()
    secret.write_text("TOKEN=first-line", encoding="utf-8")
    monkeypatch.setenv("HELPER_DATA_DIR", str(data))
    assert srv.find_cue_file("내 대본[1].csv").parent.name == "1막"                # 아래 폴더까지 이름으로 찾음
    for name in (str(secret), secret.as_posix(), "../secret.txt", "..\\secret.txt", "C:secret.txt", "//pc/share/a.csv",
                 "\\\\pc\\share\\a.csv", "1막/내 대본[1].csv", "..", ".", "", None, 5):
        with pytest.raises(ValueError, match="파일 이름만"):
            srv.find_cue_file(name)
    for name in ("*", "*.csv", "내 대본?1?.csv", "폴더.csv", "secret.txt"):          # 별표는 글자 그대로, 폴더는 파일이 아님
        with pytest.raises(FileNotFoundError):
            srv.find_cue_file(name)


@pytest.mark.parametrize("mode", ["browser", "text"])
def test_internet_server_needs_the_cue_file_contents(monkeypatch, mode):
    """녹음 재생을 막은 서버(배포본)는 화면이 큐 파일 내용을 안 보내면 폴더를 뒤지지 않고 바로 거절."""
    monkeypatch.setenv("HELPER_INPUTS", "browser,text")
    monkeypatch.setattr(srv, "find_cue_file", lambda name: pytest.fail("서버 폴더에서 큐를 찾음"))
    with pytest.raises(ValueError, match="내용이 없습니다"):
        srv.read_cues({"cue_file": "sample_cues.csv"}, mode)
    assert srv.read_cues({"cue_file": "a.csv", "cue_csv": SAMPLE_CSV.read_text(encoding="utf-8")}, mode)[0]


def test_inputs_limited(monkeypatch):
    monkeypatch.setenv("HELPER_INPUTS", "browser,text")
    with TestClient(srv.app) as client:
        assert client.get("/health").json()["inputs"] == ["browser", "text"]
        with client.websocket_connect("/ws") as ws:
            ws.send_json(start_msg(input="file"))
            err = receive_until(ws, lambda g: any(m["type"] == "engine.error" for m in g))[-1]
    assert err["during"] == "session.start" and "file" in err["message"]


def test_time_limit(monkeypatch):
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        ws.send_json(start_msg(input="text"))
        err = receive_until(ws, lambda g: any(m["type"] == "engine.error" for m in g))[-1]
    assert err["during"] == "limit" and "0.3초" in err["message"]
    assert not srv._live


def test_max_sessions(monkeypatch):
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_msg("a", input="text"))
            receive_until(a, lambda g: any(m["type"] == "input.status" for m in g))
            b.send_json(start_msg("b", input="text"))
            err = receive_until(b, lambda g: any(m["type"] == "engine.error" for m in g))[-1]
            assert "다른 사람" in err["message"]
            a.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live


def test_max_sessions_while_starting(monkeypatch):
    """회차를 여는 사이(엔진 준비 중)에 들어온 다른 회차도 동시 회차 제한에 걸린다.
    예전에는 여는 중인 회차를 세지 않아서 둘 다 열렸다 (11/26 CI 가 느릴 때 test_max_sessions 가 실패한 원인)."""
    monkeypatch.setenv("HELPER_MAX_SESSIONS", "1")
    real = srv.start_session

    def slow(msg, emit):
        time.sleep(1.0)          # 엔진 준비가 오래 걸리는 때
        return real(msg, emit)

    monkeypatch.setattr(srv, "start_session", slow)
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as a, client.websocket_connect("/ws") as b:
            a.send_json(start_msg("a", input="text"))
            time.sleep(0.2)      # a 가 아직 여는 중
            b.send_json(start_msg("b", input="text"))
            got = receive_until(b, lambda g: any(m["type"] in ("engine.error", "input.status") for m in g), limit=20)
            assert got[-1]["type"] == "engine.error" and "다른 사람" in got[-1]["message"]
            receive_until(a, lambda g: any(m["type"] == "input.status" for m in g))
            a.send_json({"type": "session.end", "show_id": "a"})
    assert not srv._live and srv._starting == 0
