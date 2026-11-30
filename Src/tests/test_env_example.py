"""로컬 설정 예시 (Src/.env.example). 복사해서 쓰는 파일이라 측정으로 정한 코드 기본값을 덮어쓰지 않게 한다."""
from pathlib import Path

from dotenv import dotenv_values

EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def test_tuned_settings_left_blank_so_code_defaults_apply():
    """조각 길이 · 간격, 같은 요청 횟수, 이탈 판단 시간은 비워 둠 (비우면 엔진 · 코드 기본값).
    12/1 전에는 3초를 1.5초마다, 요청 1번, 이탈 3초가 적혀 있어서 whisper 는 조각이 밀리고 이탈 알림은 1초 늦었음."""
    v = dotenv_values(EXAMPLE)
    for key in ("HELPER_CHUNK_SEC", "HELPER_HOP_SEC", "GOOGLE_STT_HEDGE", "DEVIATE_AFTER_SEC", "HELPER_STT_WORKERS"):
        assert v[key] == "", key


def test_whisper_settings_match_engine_defaults(monkeypatch):
    """whisper 설정을 적어 둔 값은 엔진 기본값과 같음 (예시대로 켜도 측정한 설정 그대로)."""
    from engine.stt.whisper import WhisperEngine

    for k in ("WHISPER_MODEL", "WHISPER_THREADS", "WHISPER_VAD", "WHISPER_REP_PENALTY", "WHISPER_NO_REPEAT"):
        monkeypatch.delenv(k, raising=False)
    w = WhisperEngine()
    v = dotenv_values(EXAMPLE)
    assert v["WHISPER_MODEL"] == w.model_name and int(v["WHISPER_THREADS"]) == w.threads
    assert (v["WHISPER_VAD"] == "1") == w.vad
    assert float(v["WHISPER_REP_PENALTY"]) == w.rep_penalty and int(v["WHISPER_NO_REPEAT"]) == w.no_repeat
