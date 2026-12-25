"""배포 이미지 설정 (Src/Dockerfile). CI 는 Docker 빌드를 하지 않아서, 빌드가 깨지는 실수를 여기서 잡는다."""
import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parent.parent / "Dockerfile"
CONT = "\\"   # 줄 이음 (역슬래시 하나)


def env_values() -> dict[str, str]:
    """ENV 블록 (줄 끝 역슬래시로 이어진 줄들)의 이름=값."""
    lines = DOCKERFILE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("ENV "))
    pairs = []
    for line in lines[start:]:
        pairs.append(line.removeprefix("ENV ").strip().removesuffix(CONT).strip())
        if not line.rstrip().endswith(CONT):
            break
    return dict(item.split("=", 1) for item in pairs)


def test_env_block_parses():
    """ENV 줄마다 이름=값 하나. 11/27 에 줄바꿈 대신 역슬래시와 n 글자가 들어가 Cloud Build 가 실패한 적 있음."""
    assert CONT + "n" not in DOCKERFILE.read_text(encoding="utf-8")
    env = env_values()
    assert env and all(k and "=" not in k and " " not in v for k, v in env.items())


def test_deployed_settings():
    """배포본은 빠른 설정 (2.5초 조각을 1초마다, 동시 1회차). DEPLOY.md 와 같게."""
    env = env_values()
    assert env["HELPER_CHUNK_SEC"] == "2.5" and env["HELPER_HOP_SEC"] == "1" and env["HELPER_MAX_SESSIONS"] == "1"
    assert env["HELPER_MAX_SESSION_SEC"] == "10800"                    # 회차 1번 3시간 (배포본 12/8)
    assert env["HELPER_STT"] == "google" and env["HELPER_INPUTS"] == "browser,text"


def test_message_size_limit_is_the_same_everywhere():
    """웹소켓 메시지 크기 제한: 실행 명령마다 같은 값이고, 화면이 보내도 되는 가장 큰 큐 파일(한글 한 글자 3바이트)은 그 안에 들어옴."""
    from server.main import CUE_CSV_MAX, CUE_LINE_MAX

    src = DOCKERFILE.parent
    commands = [line for name in ("Dockerfile", "README.md", "DEPLOY.md", "OFFLINE.md", "server/main.py")
                for line in (src / name).read_text(encoding="utf-8").splitlines() if "uvicorn server.main:app" in line]
    limits = {m.group(1) if (m := re.search(r"--ws-max-size (\d+)", line)) else None for line in commands}
    assert len(commands) == 5 and len(limits) == 1 and None not in limits
    assert CUE_CSV_MAX * 3 + 10_000 < int(limits.pop())
    cues_ts = (src / "ui/src/cues.ts").read_text(encoding="utf-8")
    for name, limit in (("CUE_FILE_MAX", CUE_CSV_MAX), ("CUE_LINE_MAX", CUE_LINE_MAX)):
        assert int(re.search(rf"{name} = ([\d_]+)", cues_ts).group(1)) == limit
