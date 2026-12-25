"""엔진이 보내는 메시지가 화면의 ui/src/protocol.ts 정의와 같은 필드인지 확인 (규약이 바뀌면 여기서 깨진다)."""
import re

from conftest import SRC
from engine.protocol import deviation_alert, input_status, position_update


def ts_fields(interface: str) -> tuple[set[str], set[str]]:
    """화면 정의의 (필수 필드, 선택 필드 name?:)."""
    src = (SRC / "ui" / "src" / "protocol.ts").read_text(encoding="utf-8")
    body = re.search(rf"export interface {interface} \{{(.*?)\n\}}", src, re.S).group(1)
    fields = re.findall(r"^\s+(\w+)(\??):", body, re.M)
    return {n for n, opt in fields if not opt}, {n for n, opt in fields if opt}


def same_fields(msg: dict, interface: str) -> bool:
    """필수 필드는 모두 있고, 그 밖의 필드는 화면 정의의 선택 필드여야 한다."""
    need, opt = ts_fields(interface)
    return need <= set(msg) <= need | opt


def test_position_update_fields():
    msg = position_update(845, 0.923, 1400.7, "빛이 다시")
    assert same_fields(msg, "PositionUpdate")
    assert msg["type"] == "position.update" and msg["confidence"] == 0.92 and msg["latency_ms"] == 1400
    assert "passed_ids" not in msg                                   # 지나간 줄이 없으면 안 보냄
    with_passed = position_update(847, 0.9, 1200, "", [846])
    assert same_fields(with_passed, "PositionUpdate") and with_passed["passed_ids"] == [846]
    assert not {"lead", "heard_id", "heard_confidence"} & set(with_passed)   # 앞당긴 줄이 아니면 안 보냄
    led = position_update(848, 0.5, 1200, "", None, (847, 0.934))
    assert same_fields(led, "PositionUpdate")
    assert (led["cue_id"], led["confidence"], led["lead"], led["heard_id"], led["heard_confidence"]) == (848, 0.5, True, 847, 0.93)


def test_deviation_alert_fields():
    msg = deviation_alert("skip", 1_700_000_000_000, None)
    assert same_fields(known(msg), "DeviationAlert")
    assert msg["return_cue_id"] is None and "soft" not in msg        # 강한 알림은 soft 를 안 보냄
    soft = deviation_alert("adlib", 1_700_000_000_000, None, soft=True)
    assert same_fields(known(soft), "DeviationAlert") and soft["soft"] is True


def known(msg: dict) -> dict:
    """elapsed_ms 는 화면 protocol.ts 에 아직 없을 수 있다 (예전 화면은 모르는 칸이라 안 씀)."""
    return msg if "elapsed_ms" in ts_fields("DeviationAlert")[1] else {k: v for k, v in msg.items() if k != "elapsed_ms"}


def test_deviation_alert_tells_how_long_ago_it_started(monkeypatch):
    """이탈이 몇 ms 전에 시작했나. 엔진과 화면이 다른 컴퓨터여도 화면이 받은 시각에서 빼면 시작 시각을 알 수 있다."""
    monkeypatch.setattr("engine.protocol.time.time", lambda: 1_700_000_002.5)
    assert deviation_alert("adlib", 1_700_000_000_000, None)["elapsed_ms"] == 2500
    assert deviation_alert("skip", 1_700_000_000_000, 7)["elapsed_ms"] == 2500
    assert deviation_alert("adlib", 1_700_000_009_000, None)["elapsed_ms"] == 0      # 시계가 뒤로 가도 음수는 안 보냄


def test_input_status_fields():
    msg = input_status(1.7, "song")
    assert same_fields(msg, "InputStatus")
    assert msg["audio_level"] == 1.0


def test_input_status_audio_position_is_optional():
    assert "audio_sec" not in input_status(0.5, "dialogue")
    assert input_status(0.5, "dialogue", 12.345)["audio_sec"] == 12.35


def test_engine_error_fields():
    """화면 protocol.ts 에 EngineError 가 있으면 필드를 맞춘다 (화면 쪽이 아직 없으면 건너뜀)."""
    import pytest
    from engine.protocol import engine_error
    src = (SRC / "ui" / "src" / "protocol.ts").read_text(encoding="utf-8")
    if "export interface EngineError" not in src:
        pytest.skip("화면 protocol.ts 에 EngineError 가 아직 없음")
    assert same_fields(engine_error("키 파일이 없음", "session.start"), "EngineError")
    assert "busy" not in engine_error("키 파일이 없음", "session.start")      # 동시 회차 수가 찼을 때만 붙임
    busy = engine_error("지금 다른 사람이 쓰고 있습니다", "session.start", busy=True)
    assert same_fields(busy, "EngineError") and busy["busy"] is True
