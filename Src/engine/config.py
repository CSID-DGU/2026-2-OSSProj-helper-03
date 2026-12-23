"""설정. Src/.env 를 읽는다 (키 · 데이터 경로는 저장소에 넣지 않는다)."""
import os
from pathlib import Path

from dotenv import load_dotenv

SRC = Path(__file__).resolve().parents[1]   # Src/


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def env_int(name: str, default: int) -> int:
    return int(env(name) or default)      # .env 에 'X=' 처럼 값 없이 적혀 있으면 기본값


def env_float(name: str, default: float) -> float:
    return float(env(name) or default)


def env_path(name: str) -> Path | None:
    """경로형 설정. 상대 경로는 Src/ 기준."""
    v = env(name)
    if not v:
        return None
    p = Path(v)
    return p if p.is_absolute() else SRC / p


def load_env(path: Path) -> None:
    """.env 를 읽는다. HF_HOME(whisper 모델 폴더)은 huggingface 라이브러리가 환경 변수를 바로 읽으므로 여기서 다듬는다.
    - 'HF_HOME=' 처럼 비어 있으면 없는 것으로 (빈 값을 그대로 두면 실행한 폴더 밑 hub 에서 모델을 찾음)
    - 상대 경로는 다른 경로 설정처럼 Src/ 기준 (어디서 실행해도 같은 폴더)"""
    load_dotenv(path)
    home = os.path.expandvars(os.path.expanduser(env("HF_HOME")))
    if home:
        os.environ["HF_HOME"] = str(SRC / home)     # 절대 경로면 그대로
    else:
        os.environ.pop("HF_HOME", None)


load_env(SRC / ".env")
