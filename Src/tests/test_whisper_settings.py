"""whisper 인식 설정 기본값 (모델은 불러오지 않음)."""
from engine.stt.whisper import WhisperEngine


def test_whisper_defaults_turn_off_vad_and_suppress_repeats(monkeypatch):
    """기본: whisper 안 VAD 끔(노래 · 반주 깔린 대사를 버려서), 반복 억제 1.3, 3낱말 반복 금지. 환경 변수로 바꿀 수 있음."""
    for k in ("WHISPER_VAD", "WHISPER_REP_PENALTY", "WHISPER_NO_REPEAT"):
        monkeypatch.delenv(k, raising=False)
    w = WhisperEngine()
    assert (w.vad, w.rep_penalty, w.no_repeat) == (False, 1.3, 3)
    monkeypatch.setenv("WHISPER_VAD", "1")
    monkeypatch.setenv("WHISPER_REP_PENALTY", "1")
    monkeypatch.setenv("WHISPER_NO_REPEAT", "0")
    w = WhisperEngine()
    assert (w.vad, w.rep_penalty, w.no_repeat) == (True, 1.0, 0)
