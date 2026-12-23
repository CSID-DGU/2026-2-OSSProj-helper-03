"""faster-whisper (로컬, 인터넷 · 키 없음).

기본값 (12/1 실험, 개발/results/whisper_1201): whisper 안의 VAD(Silero)는 끔. 켜면 반주가 깔린 노래와 대사를 말소리가 아닌
것으로 보고 버려서 1차 원본 조각의 60%가 빈 결과였음 (±1큐 38.5%). 끄면 노래에서 같은 구절을 되풀이해 적는 환각이 남아서
반복 억제(repetition_penalty 1.3, 3낱말 반복 금지)를 같이 씀. 1차 38.5 → 65.1%, 2차 41.7 → 89.1% (small, 3초를 3초마다).
반복 억제는 1.5면 가사를 놓쳐 58.3%, 2초 간격은 화면 표시는 빠르지만 51.7%. 스레드 4개로도 처리 최대 2.5초라 3초 간격 실시간 가능

모델 받기 (Src 에서): python -m engine.stt.whisper          인터넷 없이 켜지는지 확인: python -m engine.stt.whisper --offline
"""
import os

from ..config import env, env_float, env_int
from .base import MissingConfig, STTEngine


def model_dir() -> str:
    """모델을 받아 두고 찾는 폴더 (.env 의 HF_HOME 밑 hub, 비우면 사용자 폴더의 .cache/huggingface/hub)."""
    from huggingface_hub.constants import HF_HUB_CACHE
    return HF_HUB_CACHE


class WhisperEngine(STTEngine):
    key = "whisper"
    mode = "chunk"

    def __init__(self):
        self.model_name = env("WHISPER_MODEL", "small")
        self.threads = env_int("WHISPER_THREADS", 4)   # 송출 노트북 CPU를 다 쓰지 않게 제한
        self.vad = env("WHISPER_VAD") == "1"          # 1 일 때만 켬 (켜면 노래 · 반주 깔린 대사를 버림)
        self.rep_penalty = env_float("WHISPER_REP_PENALTY", 1.3)   # 같은 말 되풀이 벌점 (1 = 안 씀)
        self.no_repeat = env_int("WHISPER_NO_REPEAT", 3)           # 이만큼 같은 낱말 묶음은 다시 안 씀 (0 = 안 씀)
        self.label = f"whisper-{self.model_name}"
        self.model = None

    def setup(self):
        from faster_whisper import WhisperModel
        try:
            self.model = WhisperModel(self.model_name, device="cpu", compute_type="int8", cpu_threads=self.threads)
        except FileNotFoundError as ex:      # 받아 둔 모델이 없고 인터넷도 안 됨 (huggingface LocalEntryNotFoundError)
            raise MissingConfig(f"whisper 모델({self.model_name})이 {model_dir()} 에 없음. "
                                "인터넷이 될 때 Src 폴더에서 python -m engine.stt.whisper 로 받아야 함") from ex

    def transcribe(self, audio, hints=None):
        # temperature=0: 재시도로 처리 시간이 튀지 않게 / max_new_tokens: 반복 환각이 길어지지 않게
        # initial_prompt: 대본 힌트 (hotwords 는 3초 조각에서 같은 효과라 쓰지 않음)
        segs, _ = self.model.transcribe(
            audio, language="ko", beam_size=1, temperature=0.0, vad_filter=self.vad,
            condition_on_previous_text=False, without_timestamps=True, max_new_tokens=40,
            initial_prompt=" ".join(hints) if hints else None,
            repetition_penalty=self.rep_penalty, no_repeat_ngram_size=self.no_repeat)
        return " ".join(s.text.strip() for s in segs).strip()


def _cli() -> None:
    """엔진과 같은 설정(.env)으로 모델을 받고 한 번 인식해 본다. 받는 곳과 엔진이 찾는 곳이 늘 같음."""
    import argparse

    import numpy as np

    ap = argparse.ArgumentParser(prog="python -m engine.stt.whisper", description="whisper 모델 받기 · 확인")
    ap.add_argument("--offline", action="store_true", help="인터넷을 쓰지 않고, 받아 둔 모델만으로 켜지는지 확인")
    if ap.parse_args().offline:
        os.environ["HF_HUB_OFFLINE"] = "1"   # huggingface 를 불러오기 전에 정해야 함
    eng = WhisperEngine()
    print(f"모델 {eng.model_name}, 폴더 {model_dir()}", flush=True)
    try:
        eng.setup()
    except MissingConfig as ex:
        raise SystemExit(f"실패: {ex}")
    eng.transcribe(np.zeros(16000 * 3, dtype="float32"))
    print("준비됨: " + eng.label)


if __name__ == "__main__":
    _cli()
