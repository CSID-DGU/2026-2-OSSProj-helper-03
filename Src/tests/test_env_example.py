"""로컬 설정 예시 (Src/.env.example). 복사해서 쓰는 파일이라 측정으로 정한 코드 기본값을 덮어쓰지 않게 한다."""
import re
from pathlib import Path

from dotenv import dotenv_values

EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def test_example_lists_every_setting_the_code_reads():
    """엔진 · 서버가 env("이름") 으로 읽는 설정은 모두 예시에 있고, 예시에만 있는 이름은 없음.
    12/23 전에는 예시에 적힌 값만 확인해서, 코드에 설정을 더하고 예시에 안 적은 8개를 못 잡았음."""
    src = EXAMPLE.parent
    code = "".join(p.read_text(encoding="utf-8") for d in ("engine", "server") for p in sorted((src / d).rglob("*.py")))
    read = set(re.findall(r'\benv(?:_int|_float|_path)?\(\s*"([A-Z][A-Z0-9_]+)"', code))
    listed = set(dotenv_values(EXAMPLE))
    assert len(read) > 30                              # 찾는 규칙이 깨지면 빈 채로 통과하지 않게
    assert read - listed == set(), "예시에 없는 설정"
    assert listed - read == set(), "코드가 안 읽는 설정"


def test_blank_settings_start_a_session(monkeypatch):
    """예시를 그대로 복사해 켜도 (값이 빈 설정 포함) 대사 입력 회차가 열림."""
    import server.main as srv

    for k, v in dotenv_values(EXAMPLE).items():
        if k != "HF_HOME":                             # 모델 폴더는 test_model_dir.py 에서
            monkeypatch.setenv(k, v or "")
    monkeypatch.setenv("HELPER_LOG_DIR", "off")
    pipe = srv.start_session({"show_id": "t", "cue_file": "sample_cues.csv", "input": "text"}, lambda m: None)
    try:
        assert srv.allowed_inputs() == srv.INPUT_MODES and srv.audience.limit == 200
        assert pipe.detector.after_ms == 2000
    finally:
        pipe.stop()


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
