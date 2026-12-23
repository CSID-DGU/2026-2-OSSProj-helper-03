"""접속 코드가 없거나 짧은 엔진, 다른 웹사이트에서 온 연결, 접속 코드 대입 (server/guard.py)."""
import logging

import pytest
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
