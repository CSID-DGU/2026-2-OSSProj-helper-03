"""로컬 서버 (FastAPI). 화면은 ws://localhost:8000/ws 하나로만 주고받는다 (ui/src/protocol.ts).

실행 (Src 폴더에서):  uvicorn server.main:app --port 8000 --ws-max-size 2000000

화면 → 엔진
- link.hello {client_id?}           : 연결이 열리면 한 번. 이 화면에는 link.ping 을 1초마다 보낸다 (안 보낸 예전 화면 · 평가 도구에는 안 감).
      시간 제한으로 멈춘 회차를 연 화면이면 새 연결로도 손으로 계속 보낼 수 있다 (음성인식은 다시 안 켬)
- session.start {show_id, cue_file, cue_csv?, input?} : 큐를 읽고 시작.
      input = file(녹음 파일 재생) / mic(마이크) / text(대사 입력 테스트) / browser(브라우저가 보낸 소리).
      없으면 .env 의 HELPER_INPUT. 큐는 cue_csv(화면이 보낸 큐 파일 내용, CSV 또는 자막 JSON)가 있으면 그것을, 없으면
      cue_file 이름(경로 없이)을 HELPER_DATA_DIR 에서 찾는다 (녹음 재생은 큐 파일 옆 녹음을 틀어야 해서 항상 폴더에서).
      녹음 재생을 막은 서버(HELPER_INPUTS 에 file 이 없음)는 폴더에서 찾지 않으므로 cue_csv 가 꼭 있어야 함
      resume = true, resume_cue_id = 마지막 위치: 연결이 끊겼다 다시 붙은 화면이 같은 회차를 이어서 연다.
      배포본(Cloud Run --timeout 3600)은 WebSocket 을 1시간에 끊고, 끊기면 서버는 회차를 닫으므로 1시간 넘는 공연에 필요.
      추적은 그 큐에서 다시 시작하고, 관객 화면은 비우지 않는다. 녹음 재생(file)은 녹음이 처음부터 다시 돌아서 안 됨
      client_id = 화면이 페이지를 열 때 만든 무작위 값 (없어도 됨: 예전 화면 · 평가 도구는 안 보내고, 그러면 아래 둘은 안 함)
        · 넘겨받기: 같은 client_id 의 회차가 다른 연결에 살아 있으면 그 회차를 멈추고 그 연결을 4409 로 닫은 뒤 연다.
          와이파이가 순간 끊기면 화면은 새 연결로 다시 붙는데 엔진은 예전 연결이 끊긴 줄 20 ~ 40초 모른다. 예전에는 그 회차가
          동시 회차 수(HELPER_MAX_SESSIONS)를 차지해서 이어 열기가 자기 자신에게 막혔음
        · 시간 제한(HELPER_MAX_SESSION_SEC)의 마감 시각을 client_id 별로 기억해서, resume 으로 이어 열면 남은 시간만 쓴다
          (예전에는 이어 열 때마다 처음부터 다시 셌음). 마감이 지난 이어 열기는 열지 않고 limit 오류. session.end 로 지움
- (바이너리)                         : browser 회차에서 브라우저가 보낸 소리 (16kHz 모노 PCM16 조각)
- session.end   {show_id, client_id?} : 멈춤. client_id 가 있으면 끊긴 동안 누른 종료를 화면이 다시 붙어 새 연결로 보내도 그 회차를 끝낸다
- test.say {text}                   : 대사 입력 테스트 회차에서, 친 글자를 음성인식 결과 한 번으로 보고 추적
- subtitle.send {text, source}      : 애드리브 임시 자막 송출 → 오롯플래닛 emergence 신호
- cue.send {cue_id, auto}           : 대본 큐 송출 (한 번에 한 줄) → index 신호 (암전 줄은 blackout). auto = 화면의 '자막 넘기기 자동'이
      보낸 것 (오퍼레이터가 누른 것은 false). 회차 기록에 같이 남긴다
- screen.clear                      : 관객 화면 비우기 → blackout 신호
      위 셋과 session.end 는 회차를 연 화면이 보낸 것만 관객 화면 · 송출 신호로 내보낸다 (시간 제한으로 멈춘 회차도 침).
      예전에는 공연 중에 들어왔다가 거절된 사람이 '처음으로'만 눌러도 관객 휴대폰이 모두 '끝'이 됐음 (12/23)
      · n = 화면이 붙인 번호. 있으면 내보낸 뒤 send.ack 로 답한다 (없으면 예전 화면이라 답하지 않음)
      · seen = 화면이 마지막으로 받은 link.ping 의 t. 4초(LATE_SEC)보다 오래됐으면 전달이 멈췄다 풀려 늦게 닿은 것이라 버리고
        안 나갔다고 답한다 (지난 자막이 뒤늦게 한꺼번에 뜨지 않게). session.end 는 늦어도 한다
- deviation.dismiss {since}         : 오퍼레이터가 이탈 알림을 잘못된 알림으로 닫음 → 이탈 판단을 다시 시작, 회차 기록에 남김
- listen.set {on}                   : 음성인식 멈춤 / 다시 켜기 (요금 절약). 서버 마이크 · 녹음 회차는 멈춘 동안 인식 요청을 안 보냄
      (브라우저 소리는 화면이 보내기를 멈춤). 열려 있던 이탈 알림은 약한 복귀로 닫고, 다시 켤 때 이탈 판단을 새로 시작. 회차 기록에 listen
관객 휴대폰 자막 화면 (server/audience.py): /audience 로 붙은 휴대폰에 송출한 줄 글자를 바로 보낸다 (접속 코드 없음, 보기만)
      송출 신호는 HELPER_OUTPUT 채널로 보낸다 (engine/output.py). 기본 log 는 서버 로그와 회차 기록에만 남김
- position.set {cue_id}             : 오퍼레이터 위치 맞추기 (추적 위치를 이 큐로, 이탈 판단도 여기서 다시. 시간 제한으로 멈춘 뒤에는 그 위치만 돌려줌)
GET /session/audio : 진행 중인 녹음 재생 회차의 녹음 파일 (화면이 같은 녹음을 틀어 들으면서 볼 때)
- settings.update {alert_threshold} : 지금은 기록만
엔진 → 화면: position.update / deviation.alert / input.status / engine.error (회차를 못 엶 · 음성인식이 계속 실패 · 시간 제한)
      engine.error 의 busy = true: 동시 회차 수가 차서 못 엶. 화면은 이어 열기가 이것으로 거절되면 3초마다 다시 시도한다
      link.ping {t} = 연결이 살아 있다는 신호 (회차가 없거나 여는 중이어도). 와이파이에서 패킷만 사라지면 연결은 열린 채 아무것도 안 가므로,
      화면은 이것이 끊기면 그 연결을 버리고 새로 붙어 이어 연다. t = 엔진이 켜진 뒤 흐른 시간(ms)
      send.ack {n, sent, why?} = 송출 답. sent = false 면 관객에게 안 나감. why: late(늦게 닿음) / no-session(이 화면이 연 회차가 없음)
      / no-cue(모르는 큐) / empty(빈 글자) / channel(송출 채널 실패)
회차마다 인식 글자 · 추적 위치 · 알림을 HELPER_LOG_DIR(기본 Src/logs)에 JSONL 로 남긴다 (engine/session_log.py)

인터넷에 올릴 때 (Src/DEPLOY.md)
- HELPER_INPUTS=browser,text       : 서버 마이크 · 서버 녹음은 막고 브라우저 소리와 대사 입력만
- HELPER_ACCESS_CODE=...           : 화면이 ws://.../ws?code=... 로 붙어야 함 (틀리면 4401 로 닫음).
      비우면 Cloud Run 에서는 회차를 열지 않고, 노트북에서는 이 컴퓨터에서 연 화면만 받음 (server/guard.py).
      GET /health 의 code 로 상태를 봄: none / short(12글자보다 짧음) / ok
- HELPER_ALLOW_NO_CODE=1           : 접속 코드 없이 누구나 회차를 열게 함
- HELPER_MAX_SESSION_SEC=600       : 한 회차를 이 시간이 지나면 멈춤 (음성인식 요금 보호). 끊겼다 이어 열어도 처음 시작부터 셈
- HELPER_MAX_DAILY_SEC=21600       : 하루(처음 쓴 때부터 24시간)에 음성인식 회차를 모두 이만큼까지만. 비우면 끔.
      메모리에만 세서 서버가 내려갔다 다시 켜지면 0 부터 (server/guard.py DailyUse)
- HELPER_MAX_SESSIONS=3            : 동시에 도는 회차 수 (같은 화면이 다시 붙은 것은 예전 회차를 넘겨받아서 세지 않음)
- HELPER_LOG_DIR=off               : 회차 기록을 남기지 않음
"""
import asyncio
import glob
import hmac
import itertools
import json
import logging
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path, PureWindowsPath

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from engine.aligner import Aligner, parse_settings
from engine.deviation import DeviationDetector
from engine.audio_input import MicSource, PushSource, TextSource, load_wav
from engine.config import SRC, env, env_float, env_path
from engine.cue_loader import Cue, load_cues, parse_cues, read_json
from engine.output import OffChannel, Signal, clear_signal, cue_signal, make_channel, text_signal
from engine.pipeline import Pipeline, TypedInput
from engine.protocol import engine_error, position_update
from engine.session_log import SessionLog
from engine.stt import STTEngine, make_engine
from engine.vad import VADGate
from server import guard
from server.audience import cue_message, hub as audience
from server.audience import message as audience_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("helper.server")   # 화면이 보낸 값은 %.200r 로 적는다: 줄바꿈으로 가짜 로그 줄을 끼워 넣거나 로그를 채우지 못하게

_engines: dict[str, STTEngine] = {}
_audio_file: Path | None = None   # 진행 중인 녹음 재생 회차의 녹음 (GET /session/audio)
_live: set[Pipeline] = set()      # 지금 돌고 있는 회차 (HELPER_MAX_SESSIONS)
_starting = 0                     # 여는 중인 회차 수. 엔진을 준비하는 사이에 다른 회차가 열려 제한을 넘지 않게 자리를 잡아 둔다
_seats: dict[str, Callable[[], None]] = {}   # client_id → 그 화면의 회차를 맡은 연결이 자리를 내주는 함수 (넘겨받기)
_order = itertools.count(1)       # 화면 연결마다 붙은 순서
_connected: set[int] = set()      # 지금 붙어 있는 화면 연결의 순서
_newest: dict[str, int] = {}      # client_id → 그 화면이 이름을 댄(link.hello · session.start · session.end) 연결 가운데 가장 나중에 붙은 것의 순서
_deadlines: dict[str, float] = {}            # client_id → 회차 마감 시각 (time.monotonic). 이어 열어도 그대로 둔다
_on_air: object = None            # 관객 화면을 맡은 쪽: 마지막으로 회차를 연 화면의 client_id (없으면 그 연결). 회차를 끝내면 None
# 그 회차의 공연 이름 · 대본 · show_of(이어 열기가 같은 공연인지). 시간 제한으로 멈춘 뒤에도 그 화면이 대본 줄을 손으로 보낼 수 있게
_aired: tuple[str | None, dict[int, Cue], int | None] = (None, {}, None)
_wrong_codes = guard.WrongCodes()
_daily = guard.DailyUse()        # 하루에 음성인식을 쓴 시간 (HELPER_MAX_DAILY_SEC)
_last_open = float("-inf")        # 음성인식 회차를 마지막으로 연 시각 (START_GAP_SEC)
_TAKEN = object()                 # 보내기 줄에 넣는 표시: 회차를 넘겨줬으니 이 연결을 닫는다
CLOSE_TAKEN = 4409                # 같은 화면의 새 연결이 회차를 넘겨받아 예전 연결을 닫을 때의 닫기 코드
PING_SEC = 1.0                    # link.hello 를 보낸 화면에 이 간격으로 link.ping
LATE_SEC = 4.0                    # 송출에 붙어 온 seen(화면이 마지막으로 받은 link.ping)이 이보다 오래됐으면 버린다.
                                  # 멀쩡하면 1초 남짓(link.ping 간격 + 오가는 시간)이고, 와이파이가 2 ~ 3초 흔들린 것까지는 내보낸다
SENDS = ("cue.send", "subtitle.send", "screen.clear")   # 관객에게 나가는 것 (늦으면 버리는 것)
SUBTITLE_MAX = 1000                # 임시 자막 최대 글자 수 (넘는 뒤는 자름). 휴대폰 한 화면에 들어가는 것보다 훨씬 많다
SHOW_ID_MAX = 200                 # 관객 화면 메시지에 같이 가는 공연 이름의 최대 글자 수
TYPED_MAX = 1000                  # 대사 입력 한 번의 최대 글자 수 (넘는 뒤는 자름). 받자마자 맞춰 보므로 길면 그동안 엔진이 멈춘다 (10만 글자에 2초)
NOT_A_NUMBER = (TypeError, ValueError, OverflowError)   # int() 가 내는 오류 (1e999 처럼 너무 큰 수는 OverflowError)
START_GAP_SEC = 2.0               # 음성인식 회차는 앞 회차를 연 지 이만큼 지나야 연다. 회차를 닫아도 보낸 인식 요청은 끝까지 돌아서, 쉬지 않고
                                  # 새로 열면 요청이 겹쳐 요금이 늚 (12/23). 새 연결(다시 붙은 화면)은 기다렸다 열고, 같은 연결에서
                                  # 되풀이하면 거절한다 (쌓인 시작마다 기다리면 끊긴 뒤에도 자리를 오래 잡음)
CLIENT_ID_MAX = 100               # client_id 최대 글자 수 (넘으면 없는 것으로 봄)
DEADLINE_KEEP_SEC = 24 * 3600     # 지난 마감도 이만큼은 기억한다 (늦게 온 이어 열기를 거절하려고). 그 뒤에는 지움


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 서버를 켤 때 음성인식 모델을 미리 불러 둔다 (첫 회차가 몇 초 늦게 시작하지 않게)
    guard.warn_at_start()
    name = env("HELPER_STT", "whisper")
    if env("HELPER_PRELOAD", "1") == "0":
        yield
        return
    try:
        await asyncio.get_running_loop().run_in_executor(None, get_engine, name)
        log.info("음성인식 준비됨: %s", name)
    except Exception as ex:
        log.error("음성인식 준비 실패 (%s): %s — 회차 시작 때 다시 시도", name, ex)
    yield


app = FastAPI(title="Helper engine", lifespan=lifespan)


def get_engine(name: str) -> STTEngine:
    """음성인식 엔진은 한 번만 준비한다 (모델 불러오기가 몇 초 걸림)."""
    if name not in _engines:
        eng = make_engine(name)
        eng.check()
        eng.setup()
        _engines[name] = eng
    return _engines[name]


def find_cue_file(name: str) -> Path:
    """화면은 파일 이름만 보낸다 → 데이터 폴더 · 샘플 폴더에서 같은 이름을 찾는다. 경로가 든 이름은 받지 않는다.
    예전에는 경로도 받아서 데이터 폴더 밖의 파일이 열렸음 (12/23)."""
    if not isinstance(name, str) or name in ("", ".", "..") or name != PureWindowsPath(name).name:   # / 와 \ 와 C: 를 모두 가름
        raise ValueError("큐 파일은 경로 없이 파일 이름만 보내야 합니다")
    roots = [r for r in (env_path("HELPER_DATA_DIR"), SRC / "ui" / "mock") if r and r.exists()]
    for root in roots:
        hit = next((p for p in sorted(root.rglob(glob.escape(name))) if p.is_file()), None)   # 이름의 * 는 글자 그대로
        if hit:
            return hit
    raise FileNotFoundError(f"큐 파일 '{name}' 를 찾을 수 없음 (HELPER_DATA_DIR={env('HELPER_DATA_DIR')})")


def find_audio_file(cue_path: Path) -> Path:
    p = env_path("HELPER_AUDIO_FILE")
    if p:
        return p
    wavs = sorted(cue_path.parent.glob("*.wav"))
    if not wavs:
        raise FileNotFoundError(f"녹음 파일이 없음: HELPER_AUDIO_FILE 을 정하거나 {cue_path.parent} 에 .wav 를 두세요")
    return wavs[0]


INPUT_MODES = ("file", "mic", "text", "browser")
CUE_CSV_MAX = 600_000   # 화면이 보낸 큐 파일 내용의 최대 글자 수 (화면 ui/src/cues.ts CUE_FILE_MAX 와 같게). 지금까지 쓴 큐 파일은 5만 글자 아래.
                        # 한글은 한 글자가 3바이트라 웹소켓 메시지 제한(실행 명령의 --ws-max-size 2000000)보다 작아야 한다


CUE_LINE_MAX = 1000     # 대본 한 줄(화자와 합쳐)의 최대 글자 수 (화면 cues.ts CUE_LINE_MAX 와 같게). 송출하면 관객 휴대폰 모두에 가고,
                        # 이보다 길면 대개 CSV 의 따옴표가 빠져 여러 줄이 한 칸에 들어간 것. 지금까지 쓴 대본에서 가장 긴 줄은 58글자


def allowed_inputs() -> tuple[str, ...]:
    """쓸 수 있는 소리 입력. HELPER_INPUTS(쉼표로 나열)로 줄인다. 비우면 전부."""
    raw = env("HELPER_INPUTS")
    return tuple(m.strip() for m in raw.split(",") if m.strip()) if raw else INPUT_MODES


def read_cues(msg: dict, mode: str):
    """(큐 목록, 큐 파일 경로 또는 None, 기록용 이름). 화면이 보낸 내용이 있으면 그것을 쓴다."""
    text = msg.get("cue_csv")
    if text and mode != "file":
        if len(text) > CUE_CSV_MAX:
            raise ValueError(f"큐 파일이 너무 큽니다 ({CUE_CSV_MAX // 10_000}만 글자까지)")
        return short_lines(parse_cues(text)), None, str(msg.get("cue_file") or "화면에서 보낸 큐")
    if "file" not in allowed_inputs():   # 인터넷 서버: 큐 파일을 두지 않으므로 폴더에서 찾지 않는다
        raise ValueError("큐 파일 내용이 없습니다. 시작 화면에서 대본 파일을 다시 골라 주세요")
    path = find_cue_file(msg.get("cue_file", ""))
    return short_lines(load_cues(path)), path, path.name


def short_lines(cues: list) -> list:
    """대본을 그대로 돌려준다. 너무 긴 줄이 있으면 어느 줄인지 알리는 ValueError."""
    long = next((c for c in cues if len(c.speaker) + len(c.text) > CUE_LINE_MAX), None)
    if long:
        raise ValueError(f'#{long.id} 줄이 너무 깁니다 ({CUE_LINE_MAX:,}글자까지). 그 줄이나 앞줄에 따옴표(")가 빠지지 않았는지 확인해 주세요')
    return cues


def start_session(msg: dict, emit) -> Pipeline:
    global _audio_file
    mode = msg.get("input") or env("HELPER_INPUT", "file")   # 화면에서 고른 소리 입력이 먼저
    if mode not in INPUT_MODES:
        raise ValueError(f"모르는 소리 입력: {mode} ({' / '.join(INPUT_MODES)})")
    if mode not in allowed_inputs():
        raise ValueError(f"이 서버에서는 '{mode}' 입력을 쓸 수 없습니다 ({' / '.join(allowed_inputs())})")
    if msg.get("resume") and mode == "file":
        raise ValueError("엔진 연결이 끊겨 녹음 재생 회차가 멈췄습니다. 녹음은 이어서 틀 수 없어 처음부터 다시 시작해야 합니다")
    cues, cue_path, cue_name = read_cues(msg, mode)
    if mode == "text":        # 대사 입력 테스트: 소리 · 음성인식 없이 화면이 보낸 글자를 쓴다
        stt, audio, src, speed = TypedInput(), TextSource(), "대사 입력", 1.0
    else:
        stt = get_engine(env("HELPER_STT", "whisper"))
        if env("HELPER_VAD", "0") == "1" and stt.mode == "chunk":
            stt = VADGate(stt)    # 조용하고 말소리도 없는 조각은 음성인식에 보내지 않음
    if mode == "mic":
        audio = MicSource(env("HELPER_MIC_DEVICE") or None)
        audio.open()          # 장치 문제를 여기서 바로 알림
        src, speed = f"마이크 {audio.name} ({audio.rate}Hz)", 1.0
    elif mode == "browser":   # 소리는 WebSocket 바이너리로 들어온다 (ws_endpoint)
        audio, src, speed = PushSource(), "브라우저 소리", 1.0
    elif mode == "file":
        audio_path = find_audio_file(cue_path)
        audio, src = load_wav(audio_path), f"녹음 {audio_path.name}"
        speed = env_float("HELPER_SPEED", 1.0)
    _audio_file = audio_path if mode == "file" else None
    align = parse_settings(env("HELPER_ALIGN"))
    detect = parse_settings(env("HELPER_DETECT"), DeviationDetector)
    log.info("큐 %.200r, %s, 음성인식 %s%s%s", cue_name, src, stt.label, f", 추적기 {align}" if align else "",
             f", 이탈 감지 {detect}" if detect else "")
    pipe = Pipeline(cues, audio, stt, emit,
                    hints=env("HELPER_HINTS", "1") != "0",
                    chunk_sec=env_float("HELPER_CHUNK_SEC", stt.chunk_sec),   # 비우면 음성인식 엔진의 권장값
                    hop_sec=env_float("HELPER_HOP_SEC", stt.hop_sec) or None,
                    song_hop_sec=env_float("HELPER_SONG_HOP_SEC", 0.0) or None,   # 노래 구간 간격 (비우면 끔)
                    deviate_after=env_float("DEVIATE_AFTER_SEC", 2.0),
                    speed=speed, aligner_kw=align, detector_kw=detect)
    record = open_session_log(str(msg.get("show_id") or ""))
    if record:
        pipe.record = record
        record("start", show_id=msg.get("show_id"), cue_file=cue_name, input=mode, source=src,
               stt=stt.label, hints=pipe.hints, chunk_sec=pipe.chunk_sec, hop_sec=pipe.hop_sec, song_hop_sec=pipe.song_hop_sec, workers=pipe.workers,
               align=align, detect=detect, cues=len(pipe.aligner.items))
        log.info("회차 기록: %s", record.path)
    pipe.start()
    return pipe


def open_session_log(show_id: str) -> SessionLog | None:
    """HELPER_LOG_DIR(비우면 Src/logs)에 회차 기록을 연다. off 면 남기지 않음."""
    if env("HELPER_LOG_DIR").lower() == "off":
        return None
    return SessionLog.open_in(env_path("HELPER_LOG_DIR") or SRC / "logs", show_id)


@app.get("/session/audio")
def session_audio():
    """녹음 재생 회차의 녹음 파일. 화면이 같은 녹음을 엔진 재생 위치(input.status 의 audio_sec)에 맞춰 튼다."""
    if _audio_file is None or not _audio_file.exists():
        raise HTTPException(404, "녹음 재생 회차가 아님")
    return FileResponse(_audio_file, media_type="audio/wav")


@app.get("/health")
def health():
    return {"ok": True, "stt": env("HELPER_STT", "whisper"), "inputs": list(allowed_inputs()), "code": guard.code_state()}


def minutes(sec: float) -> str:
    return f"{sec / 60:g}분" if sec >= 60 else f"{sec:g}초"


BY_HAND = "자막은 이 화면에서 계속 손으로 보낼 수 있습니다. "


def limit_error(limit_sec: float, by_hand: bool) -> dict:
    """by_hand: 멈춘 화면이 아직 관객 화면의 주인인지 (may_air). 공연 중이면 '처음으로'를 누르기 전에 알아야 한다"""
    return engine_error(f"한 회차는 {minutes(limit_sec)}까지 쓸 수 있어 음성인식을 멈췄습니다. {BY_HAND if by_hand else ''}"
                        "음성인식을 다시 켜려면 시작 화면에서 새로 시작하세요", "limit")


def daily_error(daily_sec: float, during: str, by_hand: bool) -> dict:
    """새로 시작하려던 것이면 요금이 없어 이 제한에 안 걸리는 '대사 입력'을 알려 준다 (그 입력을 받는 서버일 때)."""
    how = BY_HAND if by_hand else "시작 화면의 '시험용 설정'에서 '대사 입력'을 고르면 음성인식 없이 열 수 있습니다. " if "text" in allowed_inputs() else ""
    return engine_error(f"이 서버에서 하루에 쓸 수 있는 음성인식 시간({minutes(daily_sec)})을 다 썼습니다. {how}서버를 올린 사람에게 알려 주세요", during)


def now_ms() -> int:
    """엔진이 켜진 뒤 흐른 시간(ms). 화면 컴퓨터와 시계가 달라도 되게, 시각이 아니라 이 값을 주고받는다."""
    return int(time.monotonic() * 1000)


def is_late(msg: dict) -> bool:
    """전달이 멈췄다 풀려 뒤늦게 닿은 송출인지. seen 은 엔진이 준 값을 화면이 그대로 돌려준 것이라 두 컴퓨터의 시계와 상관없다.
    seen 이 없으면(예전 화면) 알 수 없으므로 늦지 않은 것으로 본다."""
    seen = msg.get("seen")
    return isinstance(seen, int) and now_ms() - seen > LATE_SEC * 1000


def send_key(msg: dict) -> tuple:
    """무엇을 내보내는 메시지인지. 같은 것을 다시 보냈는지 견줄 때 쓴다."""
    return msg.get("type"), msg.get("cue_id"), msg.get("text")


def show_of(msg: dict) -> int:
    """session.start 가 여는 공연을 가리는 값 (공연 이름과 대본). 화면은 이어 열 때도 처음 시작과 글자까지 같은 것을 보낸다."""
    return hash(tuple(str(msg.get(k)) for k in ("show_id", "cue_file", "cue_csv")))


def show_id_of(msg: dict) -> str | None:
    """공연 이름. 송출할 때마다 관객 휴대폰 모두에 같이 가므로 길면 자르고, 글자가 아니면 뺀다."""
    show_id = msg.get("show_id")
    return show_id[:SHOW_ID_MAX] if isinstance(show_id, str) else None


def client_id_of(msg: dict) -> str | None:
    """session.start 의 client_id. 없거나 글자가 아니거나 너무 길면 None (넘겨받기 · 마감 기억을 하지 않고 예전처럼 동작)."""
    cid = msg.get("client_id")
    return cid if isinstance(cid, str) and 0 < len(cid) <= CLIENT_ID_MAX else None


def forget_old_connections():
    """더 먼저 붙은 연결이 하나도 안 남았으면 그 화면의 순서를 지운다 (늦게 도착할 것이 없음)."""
    oldest = min(_connected, default=float("inf"))
    for cid in [c for c, order in _newest.items() if order <= oldest]:
        del _newest[cid]


def forget_old_deadlines(now: float):
    """지난 지 오래된 마감을 지운다 (기록이 끝없이 쌓이지 않게)."""
    for cid in [c for c, d in _deadlines.items() if d + DEADLINE_KEEP_SEC < now]:
        del _deadlines[cid]


@app.websocket("/audience")
async def audience_endpoint(ws: WebSocket):
    """관객 휴대폰 자막 화면 (보기만, 접속 코드 없음). HELPER_AUDIENCE_MAX 대까지."""
    await audience.serve(ws)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    global _starting, _on_air, _aired, _last_open
    await ws.accept()
    code = env("HELPER_ACCESS_CODE")
    if code and not hmac.compare_digest(ws.query_params.get("code", "").encode(), code.encode()):   # 글자 그대로는 한글이 있으면 오류가 남
        _wrong_codes.add()
        await ws.close(code=4401, reason="access code")
        return
    closed = guard.why_closed(ws.headers)   # 접속 코드가 없는 엔진에서 이 연결이 회차를 열면 안 되는 까닭
    log.info("화면 연결됨")
    loop = asyncio.get_running_loop()
    out: asyncio.Queue = asyncio.Queue()
    limit_sec = env_float("HELPER_MAX_SESSION_SEC", 0.0)
    daily_sec = env_float("HELPER_MAX_DAILY_SEC", 0.0)
    max_sessions = int(env("HELPER_MAX_SESSIONS") or 0)

    def emit(msg: dict):   # 엔진 스레드에서 부르므로 이벤트 루프로 넘긴다
        loop.call_soon_threadsafe(out.put_nowait, msg)

    async def sender():
        while True:
            msg = await out.get()
            if msg is _TAKEN:   # 보내기와 닫기가 겹치지 않게 닫기도 여기서 한다. 끊긴 연결이면 닫기가 몇 초 걸릴 수 있음
                try:
                    await ws.close(code=CLOSE_TAKEN, reason="taken over")
                except Exception as ex:
                    log.info("넘겨준 연결 닫기: %s", ex)
                return
            await ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def pinger():
        """연결이 살아 있다는 신호. 회차를 여는 동안이나 시작 화면처럼 엔진이 아무것도 안 보내는 때에도 보낸다."""
        while True:
            emit({"type": "link.ping", "t": now_ms()})
            await asyncio.sleep(PING_SEC)

    send_task = asyncio.create_task(sender())
    ping_task: asyncio.Task | None = None
    pipe: Pipeline | None = None
    show_id: str | None = None   # 관객 화면 메시지에 같이 보냄
    limit_task: asyncio.Task | None = None
    client_id: str | None = None   # 이 연결이 맡은 회차의 화면 (session.start 의 client_id)
    opened_at = float("-inf")      # 이 연결이 음성인식 회차를 마지막으로 연 시각
    taken = False                  # 같은 화면의 새 연결이 회차를 넘겨받았음. 이 연결은 닫히는 중이라 더 받지 않는다
    me: object = object()          # 관객 화면을 누가 맡았는지 견줄 때의 이 화면 (client_id 를 알면 그것)
    script: tuple[dict | None, Aligner | None] = (None, None)   # 멈춘 회차의 대본과, 줄을 옮길 때 물어볼 추적기
    try:
        channel = make_channel()   # 송출 신호 채널 (HELPER_OUTPUT, engine/output.py)
    except ValueError as ex:
        log.error("%s. 송출 신호를 보내지 않음", ex)
        channel = OffChannel()

    def send_signal(signal: Signal) -> bool:
        try:
            channel.send(signal)
        except Exception as ex:   # 송출 채널이 실패해도 추적은 계속한다. 오퍼레이터는 기존 방식으로 송출
            log.error("송출 신호 실패 (%s): %s", signal.kind, ex)
            return False
        if pipe:
            pipe.record("signal", signal=signal.kind, **signal.data())
        return True

    last_out: tuple[tuple, int] | None = None   # 마지막으로 내보낸 것과 그때 (now_ms)

    def answer(msg: dict, why: str | None = None):
        """번호(n)가 붙은 송출에 답한다: 관객에게 내보냈는지, 아니면 왜 안 나갔는지. 번호가 없으면(예전 화면) 답하지 않는다."""
        nonlocal last_out
        if why is None:
            last_out = send_key(msg), now_ms()
        n = msg.get("n")
        if isinstance(n, int):
            emit({"type": "send.ack", "n": n, "sent": why is None, **({"why": why} if why else {})})

    def already_out(msg: dict) -> bool:
        """이미 내보낸 것을, 나간 줄 모르는 화면이 다시 보낸 것인지. 화면이 마지막으로 받은 신호(seen)가 내보낸 때보다 앞이면 그 답을
        아직 못 본 것이다. 전달이 3초쯤 멈췄다 풀리면 처음 것과 다시 보낸 것이 같이 닿아 송출 신호가 두 번 갔음 (QA 12/24).
        답을 본 뒤에 같은 줄을 또 누른 것은 일부러 누른 것이라 내보낸다"""
        seen = msg.get("seen")
        return last_out is not None and last_out[0] == send_key(msg) and isinstance(seen, int) and seen <= last_out[1]

    def stop_pipe():
        nonlocal pipe, limit_task, client_id
        if pipe:
            pipe.stop()
            _live.discard(pipe)
            _daily.stop(pipe)
        pipe = None
        if limit_task:
            limit_task.cancel()
            limit_task = None
        if client_id and _seats.get(client_id) is hand_over:
            del _seats[client_id]
        client_id = None   # 마감(_deadlines)은 남긴다: 끊겼다 이어 열 때 남은 시간만 쓰게

    def hand_over():
        """같은 화면(client_id)의 새 연결이 부른다: 이 연결의 회차를 멈추고 자리를 비운 뒤 4409 로 닫는다."""
        nonlocal taken
        taken = True
        stop_pipe()
        loop.call_soon_threadsafe(out.put_nowait, _TAKEN)

    def may_air() -> bool:
        """이 화면이 관객 화면을 바꿔도 되는지: 이 연결에 회차가 돌고 있거나, 마지막으로 회차를 연 것이 이 화면일 때(시간 제한으로
        멈춘 뒤). 예전에는 안 가려서, 공연 중에 들어왔다가 거절된 사람이 '처음으로'만 눌러도 관객 화면이 '끝'이 됐음."""
        return pipe is not None or _on_air == me

    def outdated(who: object) -> bool:
        """같은 화면이 나보다 나중에 붙은 연결로 이미 말을 걸었는지(link.hello · session.start · session.end). 그러면 이 연결은 화면이 버린
        것이고, 지금 온 메시지는 전달이 멈춘 동안 갇혀 있던 것이다. 예전에는 갇혀 있던 session.start 가 늦게 닿으면 '새 연결로 다시 온 것'으로
        보고 지금 쓰는 연결의 회차를 빼앗아 끝냈음 (12/24)"""
        return _newest.get(who, order) > order

    async def time_limit(p: Pipeline, wait: float, error_of: Callable[[bool], dict]):
        await asyncio.sleep(max(0.0, wait))
        if pipe is p:
            stop_pipe()
            error = error_of(may_air())
            log.info("회차를 멈춤: %s", error["message"])
            emit(error)

    order = next(_order)
    _connected.add(order)
    try:
        while True:
            data = await ws.receive()
            if data["type"] == "websocket.disconnect":
                break
            if taken:
                continue
            if data.get("bytes") is not None:      # 브라우저 소리
                if pipe and isinstance(pipe.source, PushSource):
                    pipe.source.feed(data["bytes"])
                continue
            try:
                msg = read_json(data.get("text") or "")
            except (ValueError, RecursionError):   # 글자가 깨졌거나, 숫자 · 괄호가 터무니없이 긺
                log.warning("JSON 이 아닌 메시지 무시")
                continue
            if not isinstance(msg, dict):   # 틀린 메시지 하나로 연결이 끊기고 회차가 끝나지 않게
                log.warning("모양이 틀린 메시지 무시: %.200r", msg)
                continue
            kind = msg.get("type")
            cid = client_id_of(msg) if kind in ("link.hello", "session.start", "session.end") else None
            if outdated(cid or me):
                log.info("화면이 이미 새 연결로 옮겨 가서, 예전 연결에 늦게 온 것을 버리고 닫음: %.50r", kind)
                hand_over()
                continue
            if cid and not closed:   # 다른 사이트가 보낸 것까지 적으면 우리 화면의 연결이 '버린 연결'이 되어 닫힌다
                _newest[cid] = order
            if kind == "link.hello":
                ping_task = ping_task or asyncio.create_task(pinger())
                if cid and _on_air == cid and cid not in _seats and not closed:
                    # 시간 제한으로 멈춘 화면이 끊겼다 다시 붙음. 멈춘 회차는 session.start 를 다시 보내지 않아서, 예전에는 모르는 화면이 돼
                    # 손으로 쓴 자막도 안 나갔음 (12/24). 회차가 아직 돌고 있으면(_seats) 이어 열기가 넘겨받을 때까지 기다린다
                    me, show_id = cid, _aired[0]
            elif kind == "session.start" and closed:   # 회차가 없으면 관객 화면 · 마이크 · 음성인식에 닿는 것이 없다
                log.warning("회차를 열지 않음: %s", closed)
                emit(engine_error(closed, "session.start"))
            elif kind == "session.start" and time.monotonic() - opened_at < START_GAP_SEC:
                emit(engine_error("방금 회차를 열었습니다. 잠시 뒤 다시 시작하세요", "session.start"))
            elif kind == "session.start":
                stop_pipe()
                me = cid or me
                resume = bool(msg.get("resume"))
                if cid and _on_air == cid and show_of(msg) != _aired[2]:
                    # 관객 화면의 주인이 다른 공연으로 옴: 앞 공연의 종료와 새 공연의 첫 시작이 안 닿은 채 끊겼다 다시 붙은 것이다. 이어 열기로 보면
                    # 시간 제한으로 멈춘 앞 공연의 대본을 쥐고 있다가 그 줄을 내보냈음 (12/24). 종료가 이제 닿은 것으로 치고 처음 시작으로 본다
                    log.info("앞 공연의 종료가 안 닿은 채 다른 공연으로 옴. 앞 공연을 끝낸 것으로 봄")
                    audience.publish(audience_message("end", _aired[0]))
                    _deadlines.pop(cid, None)
                    _on_air, _aired, resume = None, (None, {}, None), False
                if _on_air == me:   # 이어 열기가 시간 제한으로 거절돼도 관객 화면에는 같은 공연 이름으로 보내게
                    show_id = _aired[0]
                holder = _seats.get(cid) if cid else None
                if holder and holder is not hand_over:
                    # 같은 화면이 새 연결로 다시 옴: 예전 연결은 화면 쪽에서 이미 끊겼는데 엔진만 모르는 것이다.
                    # 동시 회차 수를 세기 전에 그 회차를 넘겨받아야 자기 자신에게 막히지 않는다
                    log.info("같은 화면이 새 연결로 와서 예전 연결의 회차를 넘겨받음")
                    holder()
                now = time.monotonic()
                forget_old_deadlines(now)
                if limit_sec > 0 and cid and resume and _deadlines.get(cid, now + 1) <= now:
                    log.info("이어 열기 거절: 회차 시간 제한(%s)이 이미 지남", minutes(limit_sec))
                    emit(limit_error(limit_sec, may_air()))
                    continue
                paid = (msg.get("input") or env("HELPER_INPUT", "file")) != "text"   # 대사 입력은 음성인식을 안 써서 세지 않음
                if paid and daily_sec > 0 and _daily.left(daily_sec) < 1:   # 1초도 안 남음 (제한 타이머가 조금 일찍 울려도 다시 열리지 않게)
                    log.warning("회차를 열지 않음: 하루 음성인식 시간(%s)을 다 씀", minutes(daily_sec))
                    emit(daily_error(daily_sec, "session.start", may_air()))
                    continue
                if max_sessions and len(_live) + _starting >= max_sessions:
                    emit(engine_error(f"지금 다른 사람이 쓰고 있습니다 (동시에 {max_sessions}회차까지). "
                                      "잠시 뒤 다시 시작하세요", "session.start", busy=True))
                    continue
                _starting += 1   # 넘겨받기 · 확인과 자리 잡기 사이에 await 가 없어서 다른 연결이 끼어들지 못한다
                if cid:
                    client_id = cid
                    _seats[cid] = hand_over
                try:
                    if paid:
                        await asyncio.sleep(max(0.0, _last_open + START_GAP_SEC - time.monotonic()))
                    started = await loop.run_in_executor(None, start_session, msg, emit)
                except Exception as ex:   # 키 없음 · 파일 없음 · 마이크 오류 등: 서버 로그와 화면에 알린다
                    log.error("회차 시작 실패: %.500r", str(ex))
                    emit(engine_error(str(ex), "session.start"))   # 원인만. '회차를 못 엶'은 화면이 붙인다
                    stop_pipe()
                    continue
                finally:
                    _starting -= 1
                if taken:   # 여는 사이에 같은 화면의 새 연결이 넘겨받음: 방금 연 것은 바로 멈춘다
                    started.stop()
                    continue
                pipe = started
                last_out = None   # 앞 회차에서 내보낸 줄과 견주지 않게
                _live.add(pipe)
                if paid:
                    _last_open = opened_at = time.monotonic()
                    _daily.start(pipe)
                show_id = show_id_of(msg)
                _on_air, _aired = me, (show_id, pipe.cues, show_of(msg))
                if resume:   # 끊겼다 다시 붙은 화면: 마지막 위치에서 이어서. 관객 화면은 그대로 둔다
                    cue_id = msg.get("resume_cue_id")
                    pipe.record("resume", cue=cue_id)
                    log.info("연결이 다시 붙어 회차를 이어서 엶 (#%.50r)", cue_id)
                    if isinstance(cue_id, int) and not pipe.jump_to(cue_id):
                        log.warning("이어서 열 위치를 모름: #%s", cue_id)
                else:
                    audience.publish(audience_message("none", show_id))
                limits: list[tuple[float, Callable[[bool], dict]]] = []   # (남은 시간, 다 됐을 때 보낼 오류)
                if paid and daily_sec > 0:
                    limits.append((_daily.left(daily_sec), partial(daily_error, daily_sec, "limit")))
                if limit_sec > 0:
                    # 처음 시작이면 새 마감, 이어 열기면 처음 정한 마감 그대로 (화면이 보낸 값은 쓰지 않고 엔진이 기억한 것만).
                    # client_id 가 없으면 기억할 곳이 없어 예전처럼 매번 새로 센다
                    now = time.monotonic()
                    deadline = _deadlines.get(cid) if cid and resume else None
                    if deadline is None:
                        deadline = now + limit_sec
                    if cid:
                        _deadlines[cid] = deadline
                    limits.append((deadline - now, partial(limit_error, limit_sec)))
                if limits:
                    limit_task = asyncio.create_task(time_limit(pipe, *min(limits, key=lambda x: x[0])))
            elif kind == "session.end" and closed:   # 화면 번호(client_id)를 알아도 다른 사이트가 회차를 끝내지 못하게
                log.warning("회차를 끝내지 않음: %s", closed)
                answer(msg, "no-session")
            elif kind == "session.end":
                if cid and not pipe:
                    # 끊긴 동안 '회차 종료'를 누른 화면이 다시 붙어 보낸 것. 엔진이 예전 연결이 끊긴 줄 아직 모르면 그 회차를 멈춘다
                    me = cid
                    show_id = show_id_of(msg)
                    _deadlines.pop(cid, None)
                    holder = _seats.get(cid)
                    if holder and holder is not hand_over:
                        holder()
                if client_id:
                    _deadlines.pop(client_id, None)   # 끝낸 회차의 마감은 지운다
                ours = may_air()
                stop_pipe()
                if not ours:
                    log.info("이 화면이 연 회차가 없어 관객 화면은 그대로 둠: %.200r", msg.get("show_id"))
                    answer(msg, "no-session")
                    continue
                if _on_air == me:
                    _on_air, _aired = None, (None, {}, None)
                audience.publish(audience_message("end", show_id))
                answer(msg)
                log.info("회차 종료: %.200r", msg.get("show_id"))
            elif kind in SENDS and may_air() and already_out(msg):   # 늦게 닿았어도 이미 나간 것이므로 먼저 본다
                log.info("이미 내보낸 것을 다시 보냄. 답만 함: %s", kind)
                answer(msg)
            elif kind in SENDS and (not may_air() or is_late(msg)):
                why = "late" if may_air() else "no-session"
                log.warning("내보내지 않음 (%s): %s", "늦게 닿음" if why == "late" else "이 화면이 연 회차가 없음", kind)
                if pipe:
                    pipe.record("unsent", what=kind, why=why)
                answer(msg, why)
            elif kind == "test.say":
                if not pipe:
                    log.warning("test.say: 진행 중인 회차가 없음")
                else:
                    try:
                        pipe.say(str(msg.get("text") or "")[:TYPED_MAX])
                    except ValueError as ex:   # 녹음 · 마이크 회차에 온 대사 입력
                        log.warning("test.say 무시: %s", ex)
            elif kind == "position.set":
                try:
                    cue_id = int(msg.get("cue_id"))
                except NOT_A_NUMBER:
                    log.warning("position.set: cue_id 가 숫자가 아님: %.200r", msg)
                    continue
                if pipe:
                    moved = pipe.jump_to(cue_id)
                else:
                    # 시간 제한으로 멈춘 회차: 추적기가 없으므로 그 대본으로 한 번 만들어 물어본다 (음향 줄을 눌렀을 때 가는 곳이 공연 중과 같게).
                    # 화면은 엔진이 돌려준 위치로만 옮겨서, 예전에는 배우가 앞서 있어도 멈춘 자리부터 한 줄씩 다 보내야 했음 (QA 12/24).
                    # 음성인식은 켜지지 않는다
                    if may_air() and script[0] is not _aired[1]:
                        script = _aired[1], Aligner(list(_aired[1].values()))
                    moved = may_air() and script[1].jump_to(cue_id)
                    if moved:
                        emit(position_update(script[1].current.id, 1.0, 0, ""))
                if not moved:
                    log.warning("position.set 무시: 회차가 없거나 모르는 큐 #%s", cue_id)
            elif kind == "subtitle.send":
                # 애드리브 임시 자막 → 긴급 문구 신호 (emergence)
                text = str(msg.get("text") or "").strip()[:SUBTITLE_MAX]
                log.info("임시 자막 송출 (%.50r): %.200r", msg.get("source"), text)
                if pipe:
                    pipe.record("subtitle", text=text, source=msg.get("source"))
                if text:
                    ok = send_signal(text_signal(text))
                    audience.publish(audience_message("line", show_id, text))
                    answer(msg, None if ok else "channel")
                else:
                    answer(msg, "empty")
            elif kind == "cue.send":
                # 대본 큐 송출: 오퍼레이터가 확인하고 누른 줄 하나 → 그 줄 번호 신호 (암전 줄은 화면 끄기).
                # 가사는 화면이 묶음 첫 줄 번호를 보내고, 관객 화면에는 3 ~ 4줄 묶음을 한 번에 띄운다
                auto = bool(msg.get("auto"))
                log.info("큐 송출: #%.50r%s", msg.get("cue_id"), " (자동)" if auto else "")
                if pipe:
                    pipe.record("send", cue=msg.get("cue_id"), auto=auto)
                try:
                    cue_id = int(msg.get("cue_id"))
                except NOT_A_NUMBER:
                    log.warning("cue.send: cue_id 가 숫자가 아님: %.200r", msg)
                    answer(msg, "no-cue")
                    continue
                cues = pipe.cues if pipe else _aired[1]   # 회차가 없는데 여기까지 왔으면(may_air) 이 화면이 연 회차가 멈춘 것이다
                cue = cues.get(cue_id)
                if not cue:   # 신호도 보내지 않는다. 답은 '안 나감'인데 신호만 나가면 자막 화면과 관객 휴대폰이 달라짐
                    log.warning("cue.send: 대본에 없는 줄 #%.50r", cue_id)
                    answer(msg, "no-cue")
                    continue
                ok = send_signal(cue_signal(cue_id, cue.type))
                audience.publish(cue_message(cue, show_id, list(cues.values())))
                answer(msg, None if ok else "channel")
            elif kind == "screen.clear":
                # 관객 화면 비우기: 잘못 보낸 줄을 바로 내리거나 비상일 때 → 화면 끄기 신호
                log.info("관객 화면 비우기")
                if pipe:
                    pipe.record("clear")
                ok = send_signal(clear_signal())
                audience.publish(audience_message("blank", show_id))
                answer(msg, None if ok else "channel")
            elif kind == "deviation.dismiss":
                try:
                    since = int(msg.get("since"))
                except NOT_A_NUMBER:
                    log.warning("deviation.dismiss: since 가 숫자가 아님: %.200r", msg)
                    continue
                if pipe:
                    pipe.dismiss(since)
            elif kind == "listen.set":
                # 음성인식 멈춤 / 다시 듣기 (화면 버튼). 서버 마이크 · 녹음 파일 회차도 인식 요청을 멈춘다
                on = msg.get("on", True) is not False
                if pipe:
                    pipe.set_listening(on)
                else:
                    log.warning("listen.set: 진행 중인 회차가 없음")
            elif kind == "settings.update":
                log.info("설정 변경: %.200r", msg)
                if pipe:
                    pipe.record("settings", **{k: v for k, v in msg.items() if k not in ("type", "kind", "self")})
            else:
                log.warning("모르는 메시지: %.200r", msg)
    except WebSocketDisconnect:
        pass
    finally:
        log.info("화면 연결 끊김")
        _connected.discard(order)
        forget_old_connections()
        stop_pipe()
        send_task.cancel()
        if ping_task:
            ping_task.cancel()
