"""엔진 → 화면 메시지. 기준: ui/src/protocol.ts (필드 이름·형식을 그대로 맞춘다)."""
import time


def position_update(cue_id: int, confidence: float, latency_ms: int, transcript: str = "",
                    passed_ids: list[int] | None = None, lead: tuple[int, float] | None = None) -> dict:
    """passed_ids: 이번 이동으로 화면에 안 뜨고 지나간 줄 중 말한 것으로 보이는 줄 (있을 때만 보냄).
    lead: cue_id 가 한 줄 앞당긴 줄(aligner lead_pace)일 때만, 실제로 들은 줄과 그 줄의 신뢰도. 그때 confidence 는 늘 0.5 이하라
    이 표시를 모르는 화면은 '불확실'로 본다. 아는 화면은 자동 송출 · 불확실 판단에 heard_id · heard_confidence 를 쓴다."""
    msg = {"type": "position.update", "cue_id": int(cue_id),
           "confidence": round(max(0.0, min(1.0, confidence)), 2),
           "latency_ms": max(0, int(latency_ms)), "transcript": transcript}
    if passed_ids:
        msg["passed_ids"] = [int(i) for i in passed_ids]
    if lead:
        msg |= {"lead": True, "heard_id": int(lead[0]), "heard_confidence": round(max(0.0, min(1.0, lead[1])), 2)}
    return msg


def deviation_alert(deviation_type: str, since: int, return_cue_id: int | None, soft: bool = False) -> dict:
    """soft = 약한 알림 (줄 길이 초과로만 의심). 화면은 빨간 알림 대신 '확인 필요'로 보여 줌. 약한 알림일 때만 soft 를 붙임.
    elapsed_ms = 이탈이 시작되고 지금까지 지난 시간 (둘 다 엔진 시계). since 는 엔진 시계라 다른 컴퓨터의 화면 시각과 바로 견줄 수 없다."""
    assert deviation_type in ("skip", "repeat", "adlib")
    msg = {"type": "deviation.alert", "deviation_type": deviation_type, "since": int(since),
           "return_cue_id": None if return_cue_id is None else int(return_cue_id),
           "elapsed_ms": max(0, int(time.time() * 1000) - int(since))}
    if soft:
        msg["soft"] = True
    return msg


def engine_error(message: str, during: str, busy: bool = False) -> dict:
    """화면이 알아야 할 엔진 오류. during = session.start(회차를 못 엶) / recognize(음성인식이 계속 실패)
    / limit(인터넷에 올린 서버의 1회 사용 시간이 다 되어 회차를 멈춤).
    busy = 동시 회차 수가 차서 못 엶 (그럴 때만 붙임). 이어 열기가 이 오류로 거절되면 화면이 잠깐 다시 시도한다."""
    assert during in ("session.start", "recognize", "limit")
    msg = {"type": "engine.error", "message": str(message), "during": during}
    if busy:
        msg["busy"] = True
    return msg


def input_status(audio_level: float, segment: str, audio_sec: float | None = None) -> dict:
    """audio_sec: 녹음 재생 회차에서 엔진이 재생 중인 위치(초). 화면이 같은 녹음을 맞춰 틀 때 쓴다 (그 외에는 안 보냄)."""
    assert segment in ("dialogue", "song")
    msg = {"type": "input.status", "audio_level": round(max(0.0, min(1.0, audio_level)), 2), "segment": segment}
    if audio_sec is not None:
        msg["audio_sec"] = round(audio_sec, 2)
    return msg
