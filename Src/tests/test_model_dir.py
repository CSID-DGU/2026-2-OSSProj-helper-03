"""whisper 모델을 받는 명령과 엔진이 같은 폴더를 보는지 (12/23 QA: 문서대로 받아 두고 인터넷 없이 켜면 모델을 못 찾음).

모델은 받지 않는다. huggingface 가 폴더를 불러올 때 한 번 정하므로 실제처럼 따로 띄운 프로세스에서,
faster_whisper 만 '어느 폴더를 보는지' 적는 가짜로 바꿔서 확인한다."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from engine.stt.base import MissingConfig

SRC = Path(__file__).resolve().parents[1]
FAKE_WHISPER = '''
import os
from huggingface_hub.constants import HF_HUB_CACHE
class WhisperModel:
    def __init__(self, name, **kw): print("LOOK=" + os.path.abspath(HF_HUB_CACHE))
    def transcribe(self, *a, **kw): return [], None
'''
# CI 에는 huggingface_hub 가 없어서 폴더 정하는 규칙만 옮긴 것을 쓴다 (깔려 있으면 진짜를 씀)
FAKE_HUB = '''
import os
HF_HOME = os.path.expanduser(os.getenv("HF_HOME", os.path.join("~", ".cache", "huggingface")))
HF_HUB_CACHE = os.path.join(HF_HOME, "hub")
HF_HUB_OFFLINE = os.getenv("HF_HUB_OFFLINE") == "1"
'''
RUN = '''
import runpy, sys
import dotenv
real, env_file, what = dotenv.load_dotenv, sys.argv[1], sys.argv[2]
dotenv.load_dotenv = lambda path, **kw: real(env_file)     # 내 컴퓨터의 진짜 .env 대신 시험용 파일
if what == "download":
    sys.argv = ["whisper"]
    runpy.run_module("engine.stt.whisper", run_name="__main__")
else:
    from engine.stt import make_engine
    make_engine("whisper").setup()
'''


@pytest.mark.parametrize("line, want", [
    ("HF_HOME=                     # 설명", "{home}/.cache/huggingface/hub"),   # .env.example 을 그대로 복사
    ("", "{home}/.cache/huggingface/hub"),
    ("HF_HOME={tmp}/my models", "{tmp}/my models/hub"),
    ("HF_HOME=models/hf", "{src}/models/hf/hub"),                                # 상대 경로는 Src/ 기준
], ids=["빈 값", "줄 없음", "폴더", "상대 경로"])
def test_download_and_engine_use_same_model_dir(tmp_path, line, want):
    fake, home = tmp_path / "fake", tmp_path / "home"
    (fake / "faster_whisper").mkdir(parents=True)
    home.mkdir()
    (fake / "faster_whisper" / "__init__.py").write_text(FAKE_WHISPER, encoding="utf-8")
    if importlib.util.find_spec("huggingface_hub") is None:
        (fake / "huggingface_hub").mkdir()
        (fake / "huggingface_hub" / "__init__.py").write_text("", encoding="utf-8")
        (fake / "huggingface_hub" / "constants.py").write_text(FAKE_HUB, encoding="utf-8")
    where = {"tmp": tmp_path.as_posix(), "home": home.as_posix(), "src": SRC.as_posix()}
    env_file, run = tmp_path / "test.env", tmp_path / "run.py"
    env_file.write_text(line.format(**where) + "\n", encoding="utf-8")
    run.write_text(RUN, encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("HF_", "HUGGINGFACE_", "WHISPER_", "HELPER_")) and k != "XDG_CACHE_HOME"}
    env |= {"HOME": str(home), "USERPROFILE": str(home), "PYTHONUTF8": "1",
            "PYTHONPATH": os.pathsep.join([str(fake), str(SRC)])}
    # 받기는 Src 에서, 엔진은 다른 폴더에서 켜도 같은 곳이어야 함
    procs = [subprocess.Popen([sys.executable, str(run), str(env_file), what], cwd=cwd, env=env, text=True,
                              encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
             for what, cwd in (("download", SRC), ("engine", tmp_path))]
    outs = [p.communicate(timeout=60)[0] for p in procs]
    looks = [Path(x[5:]) for out in outs for x in out.splitlines() if x.startswith("LOOK=")]
    assert looks == [Path(want.format(**where))] * 2, outs


class FakeModels:
    """부를 때마다 errors 의 오류를 차례로 내고, None 이면 열린다. calls = 받아 둔 것만 볼지(local_files_only)."""

    def __init__(self, monkeypatch, *errors, offline=False):
        from engine.stt import whisper

        self.errors, self.calls = list(errors), []
        monkeypatch.setitem(sys.modules, "faster_whisper", type("M", (), {"WhisperModel": self.open}))
        monkeypatch.setattr(whisper, "model_dir", lambda: "모델폴더")
        monkeypatch.setattr(whisper, "offline", lambda: offline)
        self.engine = whisper.WhisperEngine()

    def open(self, name, local_files_only=False, **kw):
        self.calls.append(local_files_only)
        err = self.errors.pop(0)
        if err:
            raise err
        return "모델"


NONE = FileNotFoundError("Cannot find an appropriate cached snapshot folder")
HALF = RuntimeError("Unable to open file 'model.bin' in model '...'")     # 받다가 끊긴 것


def test_saved_model_opens_without_internet(monkeypatch, caplog):
    """받아 둔 모델이 있으면 인터넷에 안 가고 바로 연다 (HF_HUB_OFFLINE 을 깜빡해도)."""
    m = FakeModels(monkeypatch, None)
    with caplog.at_level("INFO", logger="helper.whisper"):
        m.engine.setup()
    assert m.engine.model == "모델" and m.calls == [True] and "받는 중" not in caplog.text


@pytest.mark.parametrize("first", [NONE, HALF], ids=["없음", "받다 맒"])
def test_first_run_logs_that_it_is_downloading(monkeypatch, caplog, first):
    """모델이 없거나 받다 말았으면 받는 중이라고 로그에 알리고 받는다 (예전에는 몇 분 동안 아무 말이 없었음)."""
    m = FakeModels(monkeypatch, first, None)
    with caplog.at_level("INFO", logger="helper.whisper"):
        m.engine.setup()
    assert m.engine.model == "모델" and m.calls == [True, False]
    assert "받는 중: 모델폴더" in caplog.text


@pytest.mark.parametrize("offline, calls", [(True, [True]), (False, [True, False])], ids=["오프라인 설정", "인터넷 끊김"])
def test_missing_model_message_tells_how_to_get_it(monkeypatch, offline, calls):
    """모델이 없고 받을 수도 없으면 엔진 창에 어느 폴더에 없는지와 받는 명령이 나옴 (예전에는 영어 오류만)."""
    m = FakeModels(monkeypatch, NONE, NONE, offline=offline)
    with pytest.raises(MissingConfig, match="모델폴더.*python -m engine.stt.whisper"):
        m.engine.setup()
    assert m.calls == calls


def test_other_errors_are_not_reported_as_missing_model(monkeypatch):
    """메모리 부족 같은 오류를 '모델 없음'으로 알리거나 다시 받으러 가지 않음."""
    m = FakeModels(monkeypatch, RuntimeError("mkl_malloc: failed to allocate memory"))
    with pytest.raises(RuntimeError, match="memory"):
        m.engine.setup()
    assert m.calls == [True]


@pytest.mark.parametrize("home, size, file, told", [
    ("다른 폴더", "small", "model.bin", True),
    ("Src", "small", "model.bin", False),            # HF_HOME=. 으로 이미 그 폴더를 봄
    ("다른 폴더", "medium", "model.bin", False),      # 다른 크기
    ("다른 폴더", "small", "config.json", False),     # 받다 만 것
])
def test_old_model_in_src_hub_is_pointed_out(monkeypatch, tmp_path, caplog, home, size, file, told):
    """예전에 Src/hub 로 받아진 모델이 있으면 '모델 없음' 글과 받는 중 안내에 HF_HOME=. 을 적으면 된다고 알려 준다."""
    from engine.stt import whisper

    snap = tmp_path / "Src" / "hub" / "models--Systran--faster-whisper-small" / "snapshots" / "a"
    snap.mkdir(parents=True)
    (snap / file).touch()
    m = FakeModels(monkeypatch, NONE, NONE)
    monkeypatch.setattr(whisper, "SRC", tmp_path / "Src")
    monkeypatch.setattr(whisper, "model_dir", lambda: str(tmp_path / home / "hub"))
    m.engine.model_name = size
    with caplog.at_level("INFO", logger="helper.whisper"), pytest.raises(MissingConfig) as e:
        m.engine.setup()
    assert ("HF_HOME=." in str(e.value)) == ("HF_HOME=." in caplog.text) == told
    assert "python -m engine.stt.whisper" in str(e.value)
