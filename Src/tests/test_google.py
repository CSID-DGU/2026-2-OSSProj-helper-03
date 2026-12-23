"""Google 음성인식 감싸개: 요청 모양만 본다 (가짜 클라이언트, API · 키 없이)."""
import logging
import threading

import numpy as np
import pytest

cloud_speech = pytest.importorskip("google.cloud.speech_v2.types.cloud_speech")

from engine.stt.google import GoogleEngine  # noqa: E402


class FakeClient:
    def __init__(self):
        self.calls = []

    def recognize(self, request, timeout=None):
        self.calls.append((request, timeout))
        return cloud_speech.RecognizeResponse()


def engine():
    eng = GoogleEngine()
    eng.cs, eng.client, eng.recognizer = cloud_speech, FakeClient(), "projects/p/locations/us/recognizers/_"
    return eng


def test_request_timeout_is_short():
    """느린 요청이 동시 요청 자리를 오래 붙잡지 않게 (늦은 결과는 어차피 버림)."""
    eng = engine()
    eng.transcribe(np.zeros(16000 * 3, dtype="float32"))
    assert eng.client.calls[0][1] == eng.timeout <= 5



class SlowClient(FakeClient):
    """복사본마다 다른 시간 · 실패 (보낸 순서대로 delays 를 씀)."""
    def __init__(self, delays, fail=(), error=None):
        super().__init__()
        self.delays, self.fail, self.n = list(delays), set(fail), 0
        self.error = error or RuntimeError("504")
        self.lock = threading.Lock()

    def recognize(self, request, timeout=None):
        import time
        with self.lock:                  # 복사본이 동시에 들어와도 순서 번호가 겹치지 않게
            i, self.n = self.n, self.n + 1
        time.sleep(self.delays[i])
        if i in self.fail:
            raise self.error
        return super().recognize(request, timeout)


def test_hedged_request_uses_the_first_answer():
    """같은 요청을 두 번 보내면 먼저 온 답을 쓰고, 두 복사본의 처리 시간을 요청 기록에 남긴다."""
    import time
    eng = engine()
    eng.hedge, eng.client = 2, SlowClient([0.5, 0.05])
    t0 = time.perf_counter()
    eng.transcribe(np.zeros(16000, dtype="float32"))
    assert time.perf_counter() - t0 < 0.4                 # 느린 쪽(0.5초)을 기다리지 않음
    info = eng.request_info()
    assert len(info["copies"]) >= 1 and eng.request_info() == {}   # 한 번 읽으면 비움
    time.sleep(0.6)
    assert len(info["copies"]) == 2                       # 늦은 복사본 시간도 나중에 채워짐


def test_hedged_request_survives_one_failure():
    eng = engine()
    eng.hedge, eng.client = 2, SlowClient([0.01, 0.1], fail={0})
    assert eng.transcribe(np.zeros(16000, dtype="float32")) == ""   # 실패한 복사본 대신 다른 답
    eng.client = SlowClient([0.01, 0.02], fail={0, 1})
    with pytest.raises(RuntimeError):
        eng.transcribe(np.zeros(16000, dtype="float32"))


class QuotaClient(FakeClient):
    """quota 가 참인 동안 모든 요청에 429 (google.api_core ResourceExhausted)."""
    def __init__(self, quota=True):
        super().__init__()
        self.quota = quota

    def recognize(self, request, timeout=None):
        from google.api_core.exceptions import ResourceExhausted
        if self.quota:
            self.calls.append((request, timeout))
            raise ResourceExhausted("Quota exceeded for quota metric 'Recognize requests' and limit "
                                    "'US endpoint Recognize requests per minute'")
        return super().recognize(request, timeout)


def quota_engine(client, hedge=2, cooldown=60.0):
    eng = engine()
    eng.hedge, eng.client, eng.quota_cooldown_sec = hedge, client, cooldown
    now = [1000.0]
    eng.clock = lambda: now[0]      # 기다리지 않고 시계만 넘김
    return eng, now


def sent(eng, ok=True):
    """요청 하나를 보내고 그 요청에 쓴 복사본 수 (실패해도 다시 보내지 않음)."""
    from google.api_core.exceptions import ResourceExhausted
    before = len(eng.client.calls)
    if ok:
        eng.transcribe(np.zeros(16000, dtype="float32"))
    else:
        with pytest.raises(ResourceExhausted):
            eng.transcribe(np.zeros(16000, dtype="float32"))
    if eng._pool is not None:            # 먼저 온 답을 쓰고 돌아와도 나머지 복사본이 끝날 때까지 기다린 뒤 센다
        eng._pool.shutdown(wait=True)
        eng._pool = None
    return len(eng.client.calls) - before


def test_quota_429_sends_one_copy_until_cooldown_ends(caplog):
    """429 를 받으면 쉬는 동안 같은 요청을 1번만 보내고, 지나면 GOOGLE_STT_HEDGE 값으로 돌아간다."""
    caplog.set_level(logging.INFO, logger="helper.google")
    eng, now = quota_engine(QuotaClient())
    assert sent(eng, ok=False) == 2                   # 처음엔 2번 → 둘 다 429
    assert sent(eng, ok=False) == 1                   # 쉬는 중엔 1번 (실패한 조각은 다시 안 보냄)
    eng.client.quota = False
    assert sent(eng) == 1
    assert eng.request_info() == {"quota_single": True}   # 요청 기록에 줄인 요청이라고 남김
    now[0] += 59.9                                    # 마지막 429 부터 60초가 안 지남
    assert sent(eng) == 1
    now[0] += 0.2
    assert sent(eng) == 2
    assert "copies" in eng.request_info()
    assert sent(eng) == 2
    msgs = [r.getMessage() for r in caplog.records if r.name == "helper.google"]
    assert len(msgs) == 2 and "429" in msgs[0] and "쉼 끝" in msgs[1]   # 들어갈 때 · 나올 때 한 줄씩


def test_quota_429_on_one_copy_still_uses_the_other_answer():
    """복사본 하나만 429 여도 다른 답은 쓰고, 다음 요청부터 1번만 보낸다."""
    from google.api_core.exceptions import ResourceExhausted

    eng, _ = quota_engine(SlowClient([0.01, 0.1], fail={0}, error=ResourceExhausted("Quota exceeded")))
    assert eng.transcribe(np.zeros(16000, dtype="float32")) == ""
    eng.client = FakeClient()
    assert sent(eng) == 1


def test_no_quota_error_keeps_hedge(caplog):
    """429 가 아니면 (504 등, 또는 실패 없음) 늘 같은 요청을 hedge 번 보낸다."""
    caplog.set_level(logging.INFO, logger="helper.google")
    eng, _ = quota_engine(FakeClient())
    assert [sent(eng) for _ in range(3)] == [2, 2, 2]
    eng.client = SlowClient([0.01, 0.01], fail={0, 1})   # 둘 다 504
    with pytest.raises(RuntimeError):
        eng.transcribe(np.zeros(16000, dtype="float32"))
    eng.client = FakeClient()
    assert sent(eng) == 2 and not [r for r in caplog.records if r.name == "helper.google"]


def test_quota_with_hedge_one_or_cooldown_off():
    """처음부터 1번이면 줄일 게 없고, GOOGLE_STT_QUOTA_COOLDOWN_SEC=0 이면 줄이지 않는다."""
    eng, _ = quota_engine(QuotaClient(), hedge=1)
    assert sent(eng, ok=False) == 1
    eng.client.quota = False
    assert sent(eng) == 1 and eng.request_info() == {}
    eng, _ = quota_engine(QuotaClient(), cooldown=0)
    assert sent(eng, ok=False) == 2 and sent(eng, ok=False) == 2


def test_quota_429_from_many_threads_logs_once(caplog):
    """인식 요청은 여러 스레드에서 동시에 온다: 429 가 한꺼번에 와도 줄였다는 줄은 한 번."""
    from concurrent.futures import ThreadPoolExecutor
    caplog.set_level(logging.INFO, logger="helper.google")
    eng, _ = quota_engine(QuotaClient())

    def one(_):
        try:
            eng.transcribe(np.zeros(16000, dtype="float32"))
        except Exception:
            pass

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, range(16)))
    assert len([r for r in caplog.records if r.name == "helper.google"]) == 1
    assert sent(eng, ok=False) == 1


def test_is_quota():
    from google.api_core.exceptions import DeadlineExceeded, ResourceExhausted, ServiceUnavailable

    from engine.stt.google import _is_quota
    assert _is_quota(ResourceExhausted("Quota exceeded"))
    assert _is_quota(RuntimeError("429 Quota exceeded for quota metric 'Recognize requests'"))
    assert not _is_quota(DeadlineExceeded("Deadline Exceeded"))
    assert not _is_quota(ServiceUnavailable("unavailable")) and not _is_quota(RuntimeError("504"))


def test_quota_cooldown_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_STT_QUOTA_COOLDOWN_SEC", "30")
    assert GoogleEngine().quota_cooldown_sec == 30
    monkeypatch.setenv("GOOGLE_STT_QUOTA_COOLDOWN_SEC", "")   # 비우면 기본 60초
    assert GoogleEngine().quota_cooldown_sec == 60


def test_hedge_env(monkeypatch):
    monkeypatch.setenv("GOOGLE_STT_HEDGE", "2")
    eng = GoogleEngine()
    assert eng.hedge == 2 and eng.label.endswith("x2")
    monkeypatch.setenv("GOOGLE_STT_HEDGE", "1")
    assert GoogleEngine().hedge == 1
    monkeypatch.setenv("GOOGLE_STT_HEDGE", "")      # 비우면 기본값 2 (#40)
    assert GoogleEngine().hedge == 2


def test_default_chunk_and_stream_hedge():
    from engine.stt.google import GoogleStreamEngine

    assert (GoogleEngine.chunk_sec, GoogleEngine.hop_sec) == (3.0, 1.5)
    assert GoogleStreamEngine.hedge == 1      # 스트리밍은 같은 요청을 여러 번 보내지 않음


def test_check_without_key_file(monkeypatch):
    """키 파일 없이 서버에 붙은 서비스 계정을 쓸 때(Cloud Run): 프로젝트만 적으면 통과, 둘 다 없으면 MissingConfig."""
    from engine.stt.base import MissingConfig

    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "my-project")
    GoogleEngine().check()
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "")
    with pytest.raises(MissingConfig):
        GoogleEngine().check()


def stuck(code=504):
    from google.api_core.exceptions import DeadlineExceeded, ServiceUnavailable
    return DeadlineExceeded("Deadline Exceeded") if code == 504 else ServiceUnavailable("Stream removed")


class LineClient(FakeClient):
    """연결 하나. error 가 있으면 그 오류로 실패."""
    def __init__(self, error=None):
        super().__init__()
        self.error = error

    def recognize(self, request, timeout=None):
        res = super().recognize(request, timeout)
        if self.error:
            raise self.error
        return res


def line_engine(*lines):
    eng = engine()
    eng.hedge, eng.lines, eng.client = len(lines), list(lines), lines[0]
    made = []
    eng._connect = lambda: made.append(LineClient()) or made[-1]
    return eng, made


def ask(eng, k=0):
    try:
        eng._recognize("req", k)
    except Exception as ex:
        return ex


def test_hedged_copies_use_separate_lines():
    """같은 요청 2번은 서로 다른 연결로: 하나가 막혀도 다른 연결의 답을 쓴다."""
    bad, good = LineClient(stuck()), LineClient()
    eng, _ = line_engine(bad, good)
    assert eng.transcribe(np.zeros(16000, dtype="float32")) == ""
    eng._pool.shutdown(wait=True)
    assert len(bad.calls) == len(good.calls) == 1


@pytest.mark.parametrize("code", [503, 504])
def test_stuck_line_is_replaced(code):
    """한 연결에서 두 번 연달아 응답이 없거나 끊기면 그 연결만 새로 잇는다."""
    bad, good = LineClient(stuck(code)), LineClient()
    eng, made = line_engine(bad, good)
    ask(eng)
    assert eng.lines == [bad, good] and not made      # 한 번은 그대로
    ask(eng)
    assert eng.lines == [made[0], good] and eng.client is made[0]
    assert ask(eng) is None


def test_line_failures_must_be_in_a_row():
    line = LineClient(stuck())
    eng, made = line_engine(line, LineClient())
    ask(eng)
    line.error = None
    ask(eng)                                          # 성공하면 다시 센다
    line.error = stuck()
    ask(eng)
    assert not made


def test_other_errors_and_old_lines_do_not_reconnect():
    """429 · 설정 오류는 연결 문제가 아님. 이미 바꾼 연결로 보냈던 요청이 늦게 실패해도 새 연결은 그대로."""
    from google.api_core.exceptions import InvalidArgument, ResourceExhausted
    old = LineClient(ResourceExhausted("Quota exceeded"))
    eng, made = line_engine(old, LineClient())
    for error in (ResourceExhausted("Quota exceeded"), InvalidArgument("400")):
        old.error = error
        for _ in range(3):
            ask(eng)
    assert not made
    old.error = stuck()
    ask(eng), ask(eng)
    assert len(made) == 1
    for _ in range(3):
        eng._line_failed(0, old)
    assert eng.lines[0] is made[0] and len(made) == 1


def test_setup_makes_separate_connections(monkeypatch):
    """채널마다 TCP 연결을 따로 쓰는 설정으로 hedge 개를 만든다 (연결은 첫 요청 때 생겨서 인터넷을 쓰지 않음)."""
    import google.auth
    from google.auth.credentials import AnonymousCredentials
    from google.cloud.speech_v2.services.speech.transports import SpeechGrpcTransport

    monkeypatch.setattr(google.auth, "default", lambda **kw: (AnonymousCredentials(), "p"))
    real, options = SpeechGrpcTransport.create_channel, []
    monkeypatch.setattr(SpeechGrpcTransport, "create_channel",
                        classmethod(lambda cls, host, **kw: options.append((host, dict(kw["options"]))) or real(host, **kw)))
    monkeypatch.setenv("GOOGLE_STT_HEDGE", "2")
    monkeypatch.setenv("GOOGLE_STT_LOCATION", "us")
    eng = GoogleEngine()
    eng.cred, eng.project = None, "p"
    eng.setup()
    assert len(eng.lines) == 2 and eng.lines[0] is not eng.lines[1] and eng.client is eng.lines[0]
    assert [h.split(":")[0] for h, _ in options] == ["us-speech.googleapis.com"] * 2
    assert all(o["grpc.use_local_subchannel_pool"] == 1 and o["grpc.max_reconnect_backoff_ms"] <= 2000 for _, o in options)
