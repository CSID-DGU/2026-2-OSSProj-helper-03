"""faster-whisper (로컬, 인터넷 · 키 없음).

기본값 (12/1 실험, 개발/results/whisper_1201): whisper 안의 VAD(Silero)는 끔. 켜면 반주가 깔린 노래와 대사를 말소리가 아닌
것으로 보고 버려서 1차 원본 조각의 60%가 빈 결과였음 (±1큐 38.5%). 끄면 노래에서 같은 구절을 되풀이해 적는 환각이 남아서
반복 억제(repetition_penalty 1.3, 3낱말 반복 금지)를 같이 씀. 1차 38.5 → 65.1%, 2차 41.7 → 89.1% (small, 3초를 3초마다).
반복 억제는 1.5면 가사를 놓쳐 58.3%, 2초 간격은 화면 표시는 빠르지만 51.7%. 스레드 4개로도 처리 최대 2.5초라 3초 간격 실시간 가능

모델 받기 (Src 에서): python -m engine.stt.whisper          인터넷 없이 켜지는지 확인: python -m engine.stt.whisper --offline
"""
import logging
import os
from pathlib import Path

from ..config import SRC, env, env_float, env_int
from .base import MissingConfig, STTEngine

log = logging.getLogger("helper.whisper")


def model_dir() -> str:
    """모델을 받아 두고 찾는 폴더 (.env 의 HF_HOME 밑 hub, 비우면 사용자 폴더의 .cache/huggingface/hub)."""
    from huggingface_hub.constants import HF_HUB_CACHE
    return HF_HUB_CACHE


def offline() -> bool:
    """HF_HUB_OFFLINE=1 로 켰나 (인터넷에서 모델을 받지 않음)."""
    from huggingface_hub.constants import HF_HUB_OFFLINE
    return HF_HUB_OFFLINE


def in_old_dir(name: str) -> bool:
    """예전에 Src/hub 로 받아진 모델이 있는데 지금은 다른 폴더를 보고 있나 (12/23 전에는 .env 의 HF_HOME 이 비어 있으면
    엔진을 켠 폴더 밑 hub 에 받았음)."""
    hub = SRC / "hub"
    return (Path(model_dir()).resolve() != hub.resolve()
            and any(hub.glob(f"models--*whisper-{name}/snapshots/*/model.bin")))


def _no_model(ex: Exception) -> bool:
    """받아 둔 모델이 없거나 받다 만 것 (메모리 부족 같은 다른 오류와 구분)."""
    return isinstance(ex, FileNotFoundError) or "model.bin" in str(ex)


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
        """받아 둔 모델이 있으면 인터넷에 가지 않고 그것을 쓴다 (업데이트 확인도 안 함). 없으면 받는다."""
        try:
            self.model = self._load(local_files_only=True)
            return
        except Exception as ex:
            if not _no_model(ex):
                raise
            error = ex
        old = in_old_dir(self.model_name)
        if not offline():
            log.info("whisper 모델(%s)을 인터넷에서 받는 중: %s (small 은 약 460MB, 몇 분 걸림. 다 받을 때까지 화면이 "
                     "연결되지 않음)", self.model_name, model_dir())
            if old:
                log.info("예전에 받은 모델이 Src\\hub 에 있음. 다시 받지 않으려면 엔진을 끄고 .env 에 HF_HOME=. 을 적기")
            try:
                self.model = self._load()
                log.info("whisper 모델을 다 받음")
                return
            except Exception as ex:
                if not _no_model(ex):
                    raise
                error = ex
        raise MissingConfig(f"whisper 모델({self.model_name})이 {model_dir()} 에 없음. "
                            + ("예전에 받은 모델이 Src\\hub 에 있으니 .env 에 HF_HOME=. 을 적으면 됨. 아니면 " if old else "") +
                            "인터넷이 될 때 Src 폴더에서 python -m engine.stt.whisper 로 받아야 함") from error

    def _load(self, **kw):
        from faster_whisper import WhisperModel
        return WhisperModel(self.model_name, device="cpu", compute_type="int8", cpu_threads=self.threads, **kw)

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
    logging.basicConfig(format="%(message)s")
    log.setLevel(logging.INFO)               # 받는 중이라는 안내가 보이게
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
