"""접속 코드가 없거나 짧은 엔진, 다른 웹사이트에서 온 연결, 접속 코드 대입 (server/guard.py), 요금을 막는 제한."""
import logging
import time

import pytest
from conftest import FakeSTT
from fastapi.testclient import TestClient

import server.main as srv
from server import guard

EVIL = "https://evil.example"


@pytest.fixture(autouse=True)
def no_code(monkeypatch):
    """접속 코드도 Cloud Run 도 아닌 엔진 (노트북)."""
    for name in ("HELPER_ACCESS_CODE", "HELPER_ALLOW_NO_CODE", "K_SERVICE"):
        monkeypatch.delenv(name, raising=False)


def start(ws) -> dict:
    """대사 입력 회차를 열어 보고 처음 온 답을 돌려준다."""
    ws.send_json({"type": "session.start", "show_id": "t", "cue_file": "sample_cues.csv", "input": "text"})
    return ws.receive_json()


@pytest.mark.parametrize("origin, host, ok", [
    (None, "localhost:8000", True),                                   # 평가 도구
    ("http://localhost:5173", "localhost:8000", True),
    ("http://localhost:4173", "127.0.0.1:8000", True),
    ("http://127.0.0.1:5173", "localhost:8000", True),
    ("http://[::1]:5173", "[::1]:8000", True),
    ("http://192.168.0.7:5173", "192.168.0.7:8000", True),            # 같은 와이파이의 다른 기기가 노트북 주소로 엶
    ("http://jiho-laptop:5173", "JIHO-LAPTOP:8000", True),
    ("http://laptop.local:5173", "laptop.local:8000", True),
    (EVIL, "localhost:8000", False),
    (EVIL, "192.168.0.7:8000", False),
    ("http://192.168.0.9:5173", "192.168.0.7:8000", False),           # 다른 컴퓨터가 띄운 페이지
    ("http://evil.example:8000", "evil.example:8000", False),         # 자기 이름을 127.0.0.1 로 돌려놓은 사이트
    ("http://localhost.evil.example", "localhost:8000", False),
    ("null", "localhost:8000", False),                                # 파일로 연 페이지, 가둔 iframe
    ("", "localhost:8000", False),
    ("http://[bad", "localhost:8000", False),
    ("http://", None, False),
])
def test_only_our_own_page(origin, host, ok):
    assert guard.from_here(origin, host) is ok


def test_other_site_cannot_use_an_engine_without_code(monkeypatch):
    """코드 없는 노트북 엔진: 다른 사이트에서 온 연결은 회차를 못 열고 까닭을 받는다. 폴더 경로 같은 것은 안 알려 줌."""
    monkeypatch.setattr(srv, "start_session", lambda *a: pytest.fail("회차를 열려고 함"))
    with TestClient(srv.app) as client, client.websocket_connect("/ws", headers={"origin": EVIL}) as ws:
        err = start(ws)
    assert err["type"] == "engine.error" and err["during"] == "session.start"
    assert "이 컴퓨터에서 연 화면만" in err["message"] and "\\" not in err["message"]


def test_other_site_cannot_end_a_show_even_with_the_client_id(monkeypatch):
    """코드 없는 노트북 엔진: 다른 사이트는 화면 번호(client_id)를 알아도 회차를 끝내거나 관객 화면을 '끝'으로 바꾸지 못한다."""
    monkeypatch.setattr(srv, "_seats", {})
    end = {"type": "session.end", "show_id": "t", "client_id": "page-1", "n": 1}
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ours:
        ours.send_json({"type": "session.start", "show_id": "t", "cue_file": "sample_cues.csv", "input": "text", "client_id": "page-1"})
        ours.send_json({"type": "cue.send", "cue_id": 999, "n": 0})   # 답이 오면 회차가 다 열린 것 (input.status 는 그 전에 올 수 있음)
        while ours.receive_json()["type"] != "send.ack":
            pass
        with client.websocket_connect("/ws", headers={"origin": EVIL}) as other:
            other.send_json(end)
            assert other.receive_json() == {"type": "send.ack", "n": 1, "sent": False, "why": "no-session"}
            other.send_json({**end, "type": "session.start"})
            assert other.receive_json()["type"] == "engine.error"
        assert len(srv._live) == 1 and srv.audience.current["kind"] == "none"
        ours.send_json(end)                  # 우리 화면이 보내면 끝남. 다른 사이트가 나중에 붙었다고 우리 연결을 '버린 연결'로 보지 않음
        while (msg := ours.receive_json())["type"] != "send.ack":
            pass
        assert msg["sent"] and not srv._live and srv.audience.current["kind"] == "end"


def test_other_site_does_not_get_a_stopped_show_back(monkeypatch):
    """코드 없는 노트북 엔진: 시간 제한으로 멈춘 회차를 인사(link.hello)만으로 되찾는 것도 우리 화면만 된다."""
    monkeypatch.setattr(srv, "_seats", {})
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")

    def by_hand(ws, n: int) -> bool:
        ws.send_json({"type": "subtitle.send", "text": f"안내 {n}", "source": "manual", "n": n})
        while (msg := ws.receive_json())["type"] != "send.ack":
            pass
        return msg["sent"]

    hello = {"type": "link.hello", "client_id": "page-1"}
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ours:
        ours.send_json({"type": "session.start", "show_id": "t", "cue_file": "sample_cues.csv", "input": "text", "client_id": "page-1"})
        while ours.receive_json()["type"] != "engine.error":   # 제한으로 멈춤
            pass
        with client.websocket_connect("/ws", headers={"origin": EVIL}) as other:
            other.send_json(hello)
            assert not by_hand(other, 1) and srv.audience.current["kind"] == "none"
        ours.send_json(hello)
        assert by_hand(ours, 2)              # 다른 사이트가 나중에 붙어 인사했어도 우리 연결은 그대로


@pytest.mark.parametrize("env", [{"HELPER_ACCESS_CODE": "abc"}, {"HELPER_ALLOW_NO_CODE": "1"},
                                 {"HELPER_ALLOW_NO_CODE": "1", "K_SERVICE": "helper-engine"}])
def test_origin_is_not_checked_with_a_code(monkeypatch, env):
    """배포본은 화면(Vercel)과 엔진의 주소가 다르므로 접속 코드만 본다."""
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with TestClient(srv.app) as client, client.websocket_connect("/ws?code=abc", headers={"origin": "https://ui.example"}) as ws:
        assert start(ws)["type"] == "input.status"


def test_cloud_run_without_code_opens_nothing(monkeypatch):
    """배포 명령에서 접속 코드를 빠뜨리면 아무도 회차를 못 연다 (예전에는 경고 없이 누구나 열었음)."""
    monkeypatch.setenv("K_SERVICE", "helper-engine")
    for blank in ("", "  "):
        monkeypatch.setenv("HELPER_ACCESS_CODE", blank)
        with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
            assert "HELPER_ACCESS_CODE" in start(ws)["message"]
            assert client.get("/health").json()["code"] == "none"
    assert not srv._live


@pytest.mark.parametrize("code, state", [("", "none"), ("12345678901", "short"), ("123456789012", "ok")])
def test_code_state_in_health_and_log(monkeypatch, caplog, code, state):
    """코드 상태를 /health 와 켤 때의 로그로 알리되 값은 어디에도 안 나온다. 짧은 코드도 회차는 열린다."""
    monkeypatch.setenv("HELPER_ACCESS_CODE", code)
    with caplog.at_level(logging.INFO, "helper"), TestClient(srv.app) as client:
        body = client.get("/health").text
        with client.websocket_connect(f"/ws?code={code}") as ws:
            assert start(ws)["type"] == "input.status"
    assert client.get("/health").json()["code"] == state
    assert ("짧아" in caplog.text) == (state == "short")
    assert not code or code not in body + caplog.text


def test_many_wrong_codes_are_reported_once_a_minute(monkeypatch, caplog):
    """대입하는 동안 로그는 1분에 스무 줄까지. 막지는 않아서 맞는 코드는 바로 열린다."""
    now = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    wrong = guard.WrongCodes()
    for _ in range(500):
        wrong.add()
    assert len(caplog.records) == guard.WRONG_WARN and "20번 틀림" in caplog.records[-1].message
    now[0] += 61
    wrong.add()
    assert [r.message for r in caplog.records[guard.WRONG_WARN:]] == ["앞서 1분 동안 접속 코드가 모두 500번 틀림", "접속 코드가 맞지 않아 연결을 닫음"]
    now[0] += 61
    wrong.add()                                                       # 한두 번 틀린 1분은 합계를 적지 않음
    assert caplog.records[-1].message == caplog.records[-2].message


# ── 요금: 회차 열기 간격, 하루 제한 ──

def open_session(ws, mode: str = "browser", **kw) -> dict:
    """회차를 열고 처음 온 상태(input.status)나 오류를 돌려준다."""
    ws.send_json({"type": "session.start", "show_id": "t", "cue_file": "a.csv", "cue_csv": CSV, "input": mode, **kw})
    while (msg := ws.receive_json())["type"] not in ("input.status", "engine.error"):
        pass
    return msg


CSV = "id,order,type,speaker,text\n1,1,dialogue,하나,안녕하세요\n2,2,dialogue,두리,반갑습니다\n"


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(srv, "get_engine", lambda name: FakeSTT([]))
    monkeypatch.setattr(srv, "_daily", guard.DailyUse())
    monkeypatch.setattr(srv, "_last_open", float("-inf"))


def test_sessions_open_at_most_once_per_gap(engine, monkeypatch):
    """음성인식 회차를 쉬지 않고 새로 열어도 간격(실제 2초)마다 하나씩만 열린다. 새 연결은 기다렸다 열고(끊겼다 바로 다시 붙은
    화면), 같은 연결에서 되풀이하면 거절하되 돌던 회차는 그대로 둔다. 대사 입력은 요금이 없어 기다리지 않는다."""
    monkeypatch.setattr(srv, "START_GAP_SEC", 0.5)
    opened = []
    real = srv.start_session
    monkeypatch.setattr(srv, "start_session", lambda msg, emit: opened.append((msg["input"], time.monotonic())) or real(msg, emit))
    with TestClient(srv.app) as client:
        for _ in range(3):
            with client.websocket_connect("/ws") as ws:
                assert open_session(ws)["type"] == "input.status"
                for _ in range(20):
                    ws.send_json({"type": "session.start", "input": "browser", "cue_csv": CSV, "client_id": "x"})
                ws.send_json({"type": "screen.clear", "n": 1})
                got = []
                while not got or got[-1]["type"] != "send.ack":
                    got.append(ws.receive_json())
                assert sum("잠시 뒤" in m.get("message", "") for m in got) == 20 and got[-1]["sent"]
        with client.websocket_connect("/ws") as ws:
            assert open_session(ws)["type"] == "input.status"
            ws.send_json({"type": "session.end", "show_id": "t"})
            time.sleep(0.5)
            assert open_session(ws, "text")["type"] == "input.status"       # 간격이 지나면 같은 연결에서도 열림
        with client.websocket_connect("/ws") as ws:
            t0 = time.monotonic()
            assert open_session(ws, "text")["type"] == "input.status" and time.monotonic() - t0 < 0.4
    at = [t for mode, t in opened if mode == "browser"]
    assert len(at) == 4 and all(b - a >= 0.48 for a, b in zip(at, at[1:]))


def test_daily_limit_stops_and_then_refuses(engine, monkeypatch):
    """하루 제한이 차면 도는 회차를 멈추고, 새 회차 · 이어 열기 · 새 연결을 모두 거절한다. 대사 입력은 그대로 되고, 하루가 지나면 다시 열림."""
    monkeypatch.setenv("HELPER_MAX_DAILY_SEC", "1.2")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "100")
    with TestClient(srv.app) as client:
        with client.websocket_connect("/ws") as ws:
            assert open_session(ws)["type"] == "input.status"
            while (msg := ws.receive_json())["type"] != "engine.error":
                pass
            assert msg["during"] == "limit" and "하루" in msg["message"] and "손으로 보낼 수" in msg["message"] and "대사 입력" not in msg["message"]
            ws.send_json({"type": "session.end", "show_id": "t"})
        with client.websocket_connect("/ws") as ws:
            for more in ({}, {"client_id": "다른 화면"}, {"resume": True}):
                msg = open_session(ws, **more)
                assert msg["during"] == "session.start" and "'대사 입력'" in msg["message"] and "손으로" not in msg["message"]
            monkeypatch.setenv("HELPER_INPUTS", "browser")                       # 대사 입력을 안 받는 서버에서는 권하지 않음
            assert "대사 입력" not in open_session(ws)["message"]
            monkeypatch.delenv("HELPER_INPUTS")
            assert open_session(ws, "text")["type"] == "input.status"
            srv._daily.since -= guard.DAY_SEC
            assert open_session(ws)["type"] == "input.status"
    assert not srv._live and not srv._daily.running


def test_daily_limit_is_off_by_default(engine, monkeypatch):
    monkeypatch.delenv("HELPER_MAX_DAILY_SEC", raising=False)
    srv._daily.left(1)
    srv._daily.used = 1e9
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        assert open_session(ws)["type"] == "input.status"


def test_session_limit_comes_first_when_shorter(engine, monkeypatch):
    monkeypatch.setenv("HELPER_MAX_DAILY_SEC", "100")
    monkeypatch.setenv("HELPER_MAX_SESSION_SEC", "0.3")
    with TestClient(srv.app) as client, client.websocket_connect("/ws") as ws:
        open_session(ws)
        while (msg := ws.receive_json())["type"] != "engine.error":
            pass
    assert msg["during"] == "limit" and "0.3초" in msg["message"] and 99 < srv._daily.left(100) < 100


def test_daily_use_counts_running_and_finished_sessions(monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    use = guard.DailyUse()
    assert use.left(100) == 100
    use.start("a")
    now[0] += 30
    use.start("b")
    now[0] += 10
    assert use.left(100) == 100 - 40 - 10
    use.stop("a"), use.stop("a"), use.stop("모르는 회차")
    now[0] += 5
    assert use.left(100) == 100 - 40 - 15
    now[0] += guard.DAY_SEC                                           # 하루가 지나면 도는 회차도 그때부터 다시 셈
    assert use.left(100) == 100
    now[0] += 7
    use.stop("b")
    assert use.left(100) == 93
