"""관객 휴대폰 자막 화면. 오퍼레이터가 송출한 줄을 /audience 로 붙은 휴대폰들에 바로 보낸다.

관객은 보조 화면 주소에 ?view=audience 를 붙여 휴대폰으로 열면 자막만 크게 본다 (접속 코드 없음, 보기만 함).
오롯플래닛 관객 화면은 미리 받은 자막 파일에서 번호로 줄을 찾지만, 이 화면은 자막 파일이 없으므로 엔진이 글자를 보낸다.

엔진 → 관객 메시지 하나: {"type": "audience.subtitle", "show_id", "kind", "text", "tone", "at"}
- kind  : none(공연 전, 회차 시작) / line(자막 한 줄) / blank(화면 끔: 암전 줄, 관객 화면 비우기) / end(회차 끝)
          노래 가사는 3 ~ 4줄 묶음을 한 번에 (text 에 줄바꿈으로, song_block)
- tone  : line(대사 · 가사 · 안내 · 임시 자막, 흰색) / desc(음향 같은 상황 설명, 주황색)
- 늦게 들어온 휴대폰에는 지금 화면 상태를 바로 한 번 보낸다.
- 그 밖에 link.ping 을 붙자마자 자막보다 먼저 한 번, 그 뒤 5초마다 보낸다 (회차가 없거나 끝난 뒤에도). 휴대폰이 잠들었다 깨거나 공유기를 옮겨 타면 끊겼다는
  신호도 없이 연결이 죽을 수 있어서, 화면이 이 신호가 끊긴 것을 보고 다시 붙는다. 이것을 모르는 예전 관객 화면은 버린다.
- 화면은 열 때마다 만든 무작위 번호를 주소에 붙인다 (?phone=). 같은 번호가 새로 붙으면 예전 연결을 닫고 그 자리를 넘겨준다. 말없이 죽은 연결은
  엔진이 40초쯤 뒤에야 알아서, 와이파이가 흔들려 여러 대가 다시 붙으면 정원이 두 배로 찼음. 번호가 없는 예전 화면은 전과 같다.
- 관객 화면은 보내는 것이 없다. 무엇이든 보내면 관객 화면이 아니므로 바로 닫는다 (1008).

HELPER_AUDIENCE_MAX (기본 200): 동시에 붙을 수 있는 휴대폰 수. 0 이면 관객 화면을 끈다 (붙으면 바로 닫음).
"""
import asyncio
import json
import logging
import re
import time

from fastapi import WebSocket

from engine.config import env
from engine.cue_loader import Cue

log = logging.getLogger("helper.audience")

SEND_TIMEOUT_SEC = 2.0   # 느린 휴대폰 하나 때문에 다른 휴대폰이 늦지 않게
PING_SEC = 5.0           # 휴대폰마다 이 간격으로 link.ping. 화면(ui/src/audience/useAudience.ts)은 15초 동안 아무것도 안 오면 다시 붙는다
PING = json.dumps({"type": "link.ping"})
PHONE_ID = re.compile(r"[0-9A-Za-z-]{16,64}")   # 휴대폰 번호 (화면 ui/src/audience/useAudience.ts). 모양이 다르면 없는 것으로 본다


def subtitle_text(cue: Cue) -> str:
    """관객 화면 글자 (배리어프리 자막 형식): 대사는 [화자], 가사는 ♪로 감쌈. 음향 · 안내는 그대로."""
    if cue.type == "dialogue":
        return f"[{cue.speaker}] {cue.text}" if cue.speaker else cue.text
    if cue.type == "lyric":
        body = cue.text.strip().removeprefix("♪").removesuffix("♪").strip()
        return f"♪ {body} ♪"
    return cue.text


SONG_BLOCK_MAX = 4   # 노래 가사는 이만큼까지 한 화면에 (12/3 회의: 오롯플래닛 자막은 노래 한 큐에 4줄)


def song_block(cues: list[Cue], cue_id: int) -> list[Cue]:
    """cue_id 가 든 가사 묶음 (대본 순서). 이어진 가사 줄을 3 ~ 4줄씩 고르게 나눈다: 5줄은 3 · 2, 6줄은 3 · 3, 7줄은 4 · 3.
    가사가 아니면 그 줄 하나, 없는 번호면 빈 목록. 화면(ui/src/subtitleText.ts songBlock)도 같은 규칙."""
    at = next((i for i, c in enumerate(cues) if c.id == cue_id), None)
    if at is None:
        return []
    if cues[at].type != "lyric":
        return [cues[at]]
    start, end = at, at + 1
    while start > 0 and cues[start - 1].type == "lyric":
        start -= 1
    while end < len(cues) and cues[end].type == "lyric":
        end += 1
    count = -(-(end - start) // SONG_BLOCK_MAX)
    base, extra = divmod(end - start, count)
    s = start
    for b in range(count):
        size = base + (1 if b < extra else 0)
        if at < s + size:
            return cues[s:s + size]
        s += size
    return [cues[at]]


def message(kind: str, show_id: str | None = None, text: str = "", tone: str = "line") -> dict:
    return {"type": "audience.subtitle", "show_id": show_id, "kind": kind, "text": text, "tone": tone,
            "at": int(time.time() * 1000)}


def cue_message(cue: Cue, show_id: str | None, cues: list[Cue] | None = None) -> dict:
    """송출한 큐 → 관객 메시지. 암전 줄은 화면 끔, 음향은 상황 설명(주황). 전체 큐(cues)를 주면 가사는 묶음째."""
    if cue.type == "blackout":
        return message("blank", show_id)
    if cue.type == "lyric" and cues:
        block = song_block(cues, cue.id) or [cue]
        return message("line", show_id, "\n".join(subtitle_text(c) for c in block))
    return message("line", show_id, subtitle_text(cue), "desc" if cue.type == "sound" else "line")


class AudienceHub:
    """붙어 있는 휴대폰들과 지금 화면 상태. 서버 이벤트 루프 하나에서만 쓴다."""

    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.phones: dict[str, WebSocket] = {}   # 휴대폰 번호 → 지금 연결
        self.current = message("none")

    @property
    def limit(self) -> int:
        return int(env("HELPER_AUDIENCE_MAX") or 200)

    async def serve(self, ws: WebSocket):
        """휴대폰 한 대: 지금 상태를 보내고, 연결이 끊길 때까지 기다린다 (관객은 보내는 것이 없음)."""
        await ws.accept()
        phone = ws.query_params.get("phone", "")
        phone = phone if PHONE_ID.fullmatch(phone) else None
        old = self.phones.pop(phone, None)
        if old:   # 닫기는 답 없는 상대를 기다릴 수 있어 따로 돌린다. 자리는 바로 비운다
            self.clients.discard(old)
            asyncio.create_task(self._close(old, 1000, "replaced"))
        if self.limit <= 0 or len(self.clients) >= self.limit:
            await ws.close(code=4429 if self.limit > 0 else 4403, reason="audience limit")
            return
        self.clients.add(ws)
        if phone:
            self.phones[phone] = ws
        log.info("관객 화면 연결 (%d대)", len(self.clients))
        pinger = None
        try:
            # 화면은 link.ping 을 받은 연결만 지켜본다. 자막이 먼저 가면 자막만 받고 죽은 연결을 못 알아챈다 (QA 12/24)
            await ws.send_text(PING)
            await ws.send_text(json.dumps(self.current, ensure_ascii=False))
            pinger = asyncio.create_task(self._ping(ws))
            if (await ws.receive())["type"] != "websocket.disconnect":
                log.warning("관객 연결이 메시지를 보내서 닫음")
                await ws.close(code=1008, reason="read only")
        except Exception:   # 끊김
            pass
        finally:
            if pinger:
                pinger.cancel()
            self.clients.discard(ws)
            if phone and self.phones.get(phone) is ws:
                del self.phones[phone]
            log.info("관객 화면 끊김 (%d대)", len(self.clients))

    async def _ping(self, ws: WebSocket):
        """휴대폰마다 따로 돈다. 붙은 때가 저마다 달라 200대에도 한꺼번에 보내지 않고, 멈췄을 때 화면들이 알아채는 때도 흩어진다."""
        while True:
            await asyncio.sleep(PING_SEC)
            if ws not in self.clients:   # 자막을 못 보내 이미 닫은 휴대폰
                return
            await self._broadcast(PING, [ws])

    @staticmethod
    async def _close(ws: WebSocket, code: int, reason: str):
        try:
            await ws.close(code=code, reason=reason)
        except Exception:   # 이미 끊김
            pass

    def publish(self, msg: dict):
        """상태를 바꾸고 붙어 있는 휴대폰 모두에 보낸다 (기다리지 않음. 실패한 휴대폰은 닫아서 다시 붙게 함)."""
        self.current = msg
        if self.clients:
            asyncio.get_running_loop().create_task(self._broadcast(json.dumps(msg, ensure_ascii=False)))

    async def _broadcast(self, text: str, clients: list[WebSocket] | None = None):
        clients, failed = list(self.clients) if clients is None else clients, []

        async def one(ws: WebSocket):
            try:
                await asyncio.wait_for(ws.send_text(text), SEND_TIMEOUT_SEC)
            except Exception as ex:
                self.clients.discard(ws)
                failed.append((ws, repr(ex)))

        await asyncio.gather(*(one(ws) for ws in clients))
        if failed:
            # 닫아야 휴대폰이 다시 붙어 지금 자막을 받는다. 명단에서 빼기만 하면 연결된 채로 자막이 멈춘다 (12/24)
            log.warning("관객 화면 %d대에 보내지 못해 닫음: %.200s", len(failed), failed[0][1])
            await asyncio.gather(*(self._close(ws, 1011, "send failed") for ws, _ in failed))


hub = AudienceHub()
