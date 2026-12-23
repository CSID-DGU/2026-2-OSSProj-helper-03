"""아무나 회차를 열어 요금을 쓰거나 노트북 엔진에 붙지 못하게 막는 것 (보안 점검 12/23). server/main.py 가 부른다.

- 접속 코드(HELPER_ACCESS_CODE)가 있으면 코드가 맞는 연결만 받는다 (main.py). 여기서는 코드 상태만 알린다.
- 접속 코드가 없으면
  · Cloud Run 에서는 회차를 열지 않는다. 배포 명령에서 코드를 빠뜨려도 예전에는 경고 없이 누구나 들어왔음
  · 그 밖(노트북)에서는 이 컴퓨터에서 연 화면만 받는다. 예전에는 엔진을 켠 채 다른 웹사이트를 열면 그 사이트가 ws://localhost 로
    붙어서 노트북 마이크로 회차를 열 수 있었음
- HELPER_ALLOW_NO_CODE=1 이면 코드 없이 누구나 쓰게 한다 (위 둘을 끔)
"""
import logging
import os
import time
from collections.abc import Mapping
from ipaddress import ip_address
from urllib.parse import urlsplit

from engine.config import env

log = logging.getLogger("helper.guard")

CODE_MIN = 12           # 이보다 짧은 접속 코드는 대입해서 맞힐 수 있다 (초당 1,000번이면 영문 소문자와 숫자 6글자가 25일)
WRONG_WARN = 20         # 1분 사이 이만큼 틀리면 누가 대입해 보는 것으로 보고 알린다
DAY_SEC = 24 * 3600
THIS_COMPUTER = ("localhost", "127.0.0.1", "::1")


def code_state() -> str:
    """접속 코드 상태. GET /health 에 보인다 (값은 알리지 않음): none(없음) / short(12글자보다 짧음) / ok"""
    n = len(env("HELPER_ACCESS_CODE"))
    return "none" if not n else "short" if n < CODE_MIN else "ok"


def on_cloud_run() -> bool:
    return bool(os.environ.get("K_SERVICE"))   # Cloud Run 이 스스로 넣는 값 (우리 설정이 아니라 .env.example 에는 없음)


def warn_at_start():
    """서버를 켤 때 접속 코드에 문제가 있으면 로그에 남긴다."""
    if code_state() == "short":
        log.warning("접속 코드가 %d글자보다 짧아 대입해서 맞힐 수 있습니다. 무작위로 길게 바꾸세요 (DEPLOY.md)", CODE_MIN)
    elif code_state() == "none" and on_cloud_run():
        log.warning("접속 코드가 없습니다: %s", "누구나 회차를 열 수 있음 (HELPER_ALLOW_NO_CODE=1)"
                    if env("HELPER_ALLOW_NO_CODE") == "1" else "회차를 열지 않음")


def why_closed(headers: Mapping[str, str]) -> str | None:
    """이 연결이 회차를 열면 안 되는 까닭 (화면에 그대로 보임). 열어도 되면 None."""
    if code_state() != "none" or env("HELPER_ALLOW_NO_CODE") == "1":
        return None
    if on_cloud_run():
        return "서버에 접속 코드가 정해지지 않아 회차를 열지 않습니다. 배포한 사람이 HELPER_ACCESS_CODE 를 넣어야 합니다 (DEPLOY.md)"
    if not from_here(headers.get("origin"), headers.get("host")):
        return ("접속 코드가 없는 엔진은 이 컴퓨터에서 연 화면만 받습니다. 다른 주소의 화면에서 쓰려면 엔진 설정에 "
                "HELPER_ACCESS_CODE 를 넣으세요")
    return None


def from_here(origin: str | None, host: str | None) -> bool:
    """우리 화면이 연 연결인지. 브라우저는 페이지가 있는 곳(Origin)을 늘 붙이고 페이지가 이것을 바꿀 수 없다.
    없으면 브라우저가 아니라 평가 도구다. 같은 와이파이의 다른 기기가 노트북 주소로 연 화면은 Origin 과 엔진 주소(Host)의 컴퓨터가 같다."""
    if origin is None:
        return True
    page = host_name(origin)
    return page in THIS_COMPUTER or (page is not None and page == host_name(f"//{host}") and is_local_name(page))


def host_name(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def is_local_name(name: str) -> bool:
    """IP 주소나 공유기 안에서 쓰는 컴퓨터 이름인지. 인터넷 이름(evil.example)은 주인이 그 주소를 127.0.0.1 로 바꿔서
    Origin 과 Host 를 같게 만들 수 있으므로 받지 않는다 (DNS rebinding)."""
    try:
        ip_address(name)
        return True
    except ValueError:
        return "." not in name or name.endswith(".local")


class WrongCodes:
    """틀린 접속 코드를 1분 단위로 센다. 많으면 한 번 알리고 그 1분은 더 적지 않는다 (대입하는 동안 로그가 넘치지 않게).
    세기만 하고 막지는 않는다. 모두 막으면 공격하는 사람이 오퍼레이터의 다시 붙기까지 막을 수 있고, 주소별로 막으면 공연장
    와이파이에서는 관객과 오퍼레이터가 같은 주소로 보인다. 그래서 막는 것은 길고 무작위인 코드에 맡긴다 (DEPLOY.md)."""

    def __init__(self):
        self.since = float("-inf")
        self.count = 0

    def add(self):
        now = time.monotonic()
        if now - self.since >= 60:
            if self.count > WRONG_WARN:
                log.warning("앞서 1분 동안 접속 코드가 모두 %d번 틀림", self.count)
            self.since, self.count = now, 0
        self.count += 1
        if self.count < WRONG_WARN:
            log.warning("접속 코드가 맞지 않아 연결을 닫음")
        elif self.count == WRONG_WARN:
            log.warning("접속 코드가 1분 사이 %d번 틀림. 누가 대입해 보는 것일 수 있습니다", self.count)


class DailyUse:
    """음성인식 회차가 열려 있던 시간의 합 (HELPER_MAX_DAILY_SEC). 회차 시간 제한은 끝나면 바로 새로 시작할 수 있어서, 접속 코드를 아는
    사람이 하루 내내 쓰는 것은 못 막는다. 처음 쓴 때부터 24시간이 지나면 다시 0 부터 센다.
    메모리에만 세므로 엔진이 쉬다 켜지면 지워진다. 여러 회차가 함께 돌면 각자 남은 시간을 받아 조금 넘을 수 있다."""

    def __init__(self):
        self.since = float("-inf")
        self.used = 0.0
        self.running: dict[object, float] = {}   # 도는 회차 → 세기 시작한 시각

    def left(self, daily_sec: float) -> float:
        now = time.monotonic()
        if now - self.since >= DAY_SEC:
            self.since, self.used = now, 0.0
            self.running = dict.fromkeys(self.running, now)
        return daily_sec - self.used - sum(now - t for t in self.running.values())

    def start(self, session: object):
        self.running[session] = time.monotonic()

    def stop(self, session: object):
        if session in self.running:
            self.used += time.monotonic() - self.running.pop(session)
