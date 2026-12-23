"""관객 휴대폰 자막 화면: 오퍼레이터가 송출한 줄이 /audience 로 붙은 휴대폰에 바로 간다."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

import server.main as srv
from server.audience import AudienceHub, cue_message, hub, message, song_block, subtitle_text
from engine.cue_loader import Cue


def test_subtitle_text_format():
    """대사는 [화자], 가사는 ♪로 감쌈, 음향은 주황(desc), 암전은 화면 끔."""
    assert subtitle_text(Cue(1, 1, "dialogue", "민수", "안녕")) == "[민수] 안녕"
    assert subtitle_text(Cue(2, 2, "dialogue", "", "안녕")) == "안녕"
    assert subtitle_text(Cue(3, 3, "lyric", "지영", "♪ 창밖에 비가")) == "♪ 창밖에 비가 ♪"
    assert cue_message(Cue(4, 4, "sound", "", "(빗소리)"), "t")["tone"] == "desc"
    assert cue_message(Cue(5, 5, "blackout", "", "(암전)"), "t")["kind"] == "blank"


def lyrics(n: int, start: int = 1) -> list[Cue]:
    return [Cue(start + i, start + i, "lyric", "", f"가사 {i + 1}") for i in range(n)]


def test_song_block_sizes():
    """이어진 가사는 3 ~ 4줄씩 고르게 (5줄은 3 · 2), 대사 줄에서 끊김, 가사가 아니면 한 줄."""
    def sizes(n):
        cues, out, i = lyrics(n), [], 0
        while i < n:
            block = song_block(cues, cues[i].id)
            out.append(len(block))
            i += len(block)
        return out

    assert [sizes(n) for n in range(1, 12)] == [
        [1], [2], [3], [4], [3, 2], [3, 3], [4, 3], [4, 4], [3, 3, 3], [4, 3, 3], [4, 4, 3]]
    line = Cue(10, 10, "dialogue", "민수", "안녕")
    cues = lyrics(2) + [line] + lyrics(3, start=11)
    assert [c.id for c in song_block(cues, 2)] == [1, 2]          # 대사 앞에서 끊김
    assert [c.id for c in song_block(cues, 12)] == [11, 12, 13]
    assert song_block(cues, 10) == [line]
    assert song_block(cues, 99) == []


def test_cue_message_song_block():
    """가사를 보내면 묶음 줄을 줄바꿈으로 한 번에. 전체 큐가 없으면 그 줄만."""
    cues = lyrics(7)
    assert cue_message(cues[5], "t", cues)["text"] == "♪ 가사 5 ♪\n♪ 가사 6 ♪\n♪ 가사 7 ♪"
    assert cue_message(cues[0], "t", cues)["text"].count("\n") == 3
    assert cue_message(cues[5], "t")["text"] == "♪ 가사 6 ♪"


def next_kind(ws, kind, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = ws.receive_json()
        if msg.get("kind") == kind:            # link.ping 은 kind 가 없음
            return msg
    raise AssertionError(f"{kind} 를 못 받음")


def test_audience_gets_sent_lines(sample_cues, monkeypatch):
    """회차 시작 → 큐 송출 → 임시 자막 → 화면 비우기 → 회차 끝이 순서대로 가고, 늦게 붙은 휴대폰은 지금 줄을 받는다."""
    monkeypatch.setenv("HELPER_OUTPUT", "off")
    monkeypatch.setenv("HELPER_ACCESS_CODE", "")
    hub.current = {"type": "audience.subtitle", "kind": "none", "show_id": None, "text": "", "tone": "line", "at": 0}
    line = next(c for c in sample_cues if c.type == "dialogue")
    sound = next(c for c in sample_cues if c.type == "sound")

    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone:
        assert next_kind(phone, "none")["show_id"] is None       # 붙자마자 지금 상태
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "session.start", "show_id": "관객", "cue_file": "sample_cues.csv", "input": "text"})
            assert next_kind(phone, "none")["show_id"] == "관객"
            ws.send_json({"type": "cue.send", "cue_id": line.id})
            got = next_kind(phone, "line")
            assert got["text"] == subtitle_text(line) and got["tone"] == "line"
            with client.websocket_connect("/audience") as late:   # 늦게 붙은 휴대폰
                assert next_kind(late, "line")["text"] == subtitle_text(line)
            ws.send_json({"type": "cue.send", "cue_id": sound.id})
            assert next_kind(phone, "line")["tone"] == "desc"
            ws.send_json({"type": "subtitle.send", "text": "잠깐만요", "source": "manual"})
            assert next_kind(phone, "line")["text"] == "잠깐만요"
            ws.send_json({"type": "screen.clear"})
            next_kind(phone, "blank")
            ws.send_json({"type": "session.end", "show_id": "관객"})
            assert next_kind(phone, "end")["show_id"] == "관객"


def test_audience_limit(monkeypatch):
    """HELPER_AUDIENCE_MAX 대를 넘으면 닫고, 0 이면 관객 화면을 끈다."""
    monkeypatch.setenv("HELPER_AUDIENCE_MAX", "1")
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as first:
        first.receive_json()
        with client.websocket_connect("/audience") as second:
            assert second.receive()["type"] == "websocket.close"
    monkeypatch.setenv("HELPER_AUDIENCE_MAX", "0")
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone:
        assert phone.receive()["type"] == "websocket.close"


@pytest.mark.parametrize("send", [lambda ws: ws.send_text('{"type": "session.end"}'), lambda ws: ws.send_bytes(b"x" * 100)])
def test_audience_that_sends_anything_is_closed(send):
    """관객 화면은 보내는 것이 없다. 무엇이든 보내면 닫아서 엔진 자원을 잡고 있지 못하게 하고, 다른 휴대폰은 그대로 둔다."""
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone, client.websocket_connect("/audience") as other:
        for ws in (phone, other):
            assert [ws.receive_json()["type"] for _ in range(2)] == ["link.ping", "audience.subtitle"]
        send(other)
        assert other.receive() == {"type": "websocket.close", "code": 1008, "reason": "read only"}
        assert len(hub.clients) == 1


HALF = "\\ud83d"   # JSON 에 적힌 반쪽 이모지. UTF-8 로 바꿀 수 없는 글자


def test_half_emoji_does_not_stop_the_phones(monkeypatch, tmp_path):
    """반쪽 이모지가 든 자막이나 공연 이름이 와도 그 글자만 빠지고 계속 나간다. 예전에는 보내다 난 오류를 끊긴 휴대폰으로 보고
    전부 명단에서 빼서, 연결은 살아 있는데 그 뒤 자막이 하나도 안 갔음 (12/24). 회차 기록을 켜 두면 회차까지 끝났음."""
    monkeypatch.setenv("HELPER_LOG_DIR", str(tmp_path))

    def until(ws, kind):
        while (msg := ws.receive_json())["type"] != kind:
            assert msg["type"] != "engine.error", msg
        time.sleep(0.1)
        assert len(hub.clients) == 1                               # 휴대폰이 명단에서 빠졌으면 더 기다려도 안 온다
        return msg

    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone, client.websocket_connect("/ws") as ws:
        phone.receive_json(), phone.receive_json()               # 첫 신호와 지금 상태
        ws.send_text('{"type": "session.start", "show_id": "공연%s", "cue_file": "sample_cues.csv", "input": "text"}' % HALF)
        until(ws, "input.status")
        assert next_kind(phone, "none")["show_id"] == "공연"
        for n, (sent, shown) in enumerate((("안녕" + HALF, "안녕"), (HALF, ""), ("\\ud83d\\ude00 온전한 것", "😀 온전한 것"), ("다음 자막", "다음 자막"))):
            ws.send_text('{"type": "subtitle.send", "text": "%s", "n": %d}' % (sent, n))
            assert until(ws, "send.ack")["sent"] is bool(shown)    # 남는 글자가 없으면 빈 자막이라 안 나감
            if shown:
                assert next_kind(phone, "line")["text"] == shown
    assert "안녕" in next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")


class Phone:
    """보내기가 되거나(ok), 오류가 나거나(broken), 끝나지 않는(stuck) 휴대폰."""

    def __init__(self, how: str):
        self.how, self.got, self.closed = how, [], None

    async def send_text(self, text):
        if self.how == "broken":
            raise RuntimeError("보내기 실패")
        if self.how == "stuck":
            await asyncio.sleep(60)
        self.got.append(text)

    async def close(self, code=1000, reason=None):
        self.closed = code


def test_phone_that_missed_a_line_is_closed_so_it_comes_back(monkeypatch, caplog):
    """보내기에 실패한 휴대폰은 연결을 닫는다. 휴대폰 화면은 닫히면 다시 붙어 지금 자막을 받는다. 예전에는 명단에서만 빼서
    연결된 채로 자막이 멈췄음. 나머지 휴대폰은 그대로 받는다."""
    monkeypatch.setattr("server.audience.SEND_TIMEOUT_SEC", 0.05)
    phones = [Phone(how) for how in ("ok", "broken", "stuck", "ok")]
    room = AudienceHub()
    room.clients = set(phones)

    async def send():
        with caplog.at_level("WARNING", "helper.audience"):
            room.publish(message("line", "t", "자막"))
            await asyncio.sleep(0.3)

    asyncio.run(send())
    assert [len(p.got) for p in phones] == [1, 0, 0, 1]
    assert [p.closed for p in phones] == [None, 1011, 1011, None]
    assert room.clients == {phones[0], phones[3]}
    assert len(caplog.records) == 1 and "2대" in caplog.records[0].getMessage()


def test_phone_hears_the_link_even_when_nothing_is_sent(monkeypatch):
    """붙자마자 신호와 지금 자막을 받고, 회차가 없어도 끝난 뒤에도 신호가 이어진다. 휴대폰은 이것이 끊긴 것으로 죽은 연결을 알아챈다.
    신호가 자막보다 먼저다: 휴대폰은 신호를 받은 연결만 지켜봐서, 자막만 받고 죽으면 '연결됨'인 채 멈췄음 (QA 12/24).
    신호는 회차 · 음성인식 · 휴대폰 수를 건드리지 않는다."""
    monkeypatch.setattr("server.audience.PING_SEC", 0.05)
    with TestClient(srv.app) as client, client.websocket_connect("/audience") as phone:
        assert [phone.receive_json()["type"] for _ in range(5)] == ["link.ping", "audience.subtitle"] + ["link.ping"] * 3
        assert not srv._live and len(hub.clients) == 1
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "session.start", "show_id": "신호", "cue_file": "sample_cues.csv", "input": "text"})
            ws.send_json({"type": "session.end", "show_id": "신호"})
            next_kind(phone, "end")
        assert [phone.receive_json() for _ in range(3)] == [{"type": "link.ping"}] * 3


def test_ping_closes_a_phone_it_cannot_reach(monkeypatch):
    """자막이 안 나가는 동안에도 신호를 못 보낸 휴대폰은 닫고, 떠난 휴대폰에 보내던 일은 남지 않는다."""
    monkeypatch.setattr("server.audience.SEND_TIMEOUT_SEC", 0.05)
    monkeypatch.setattr("server.audience.PING_SEC", 0.05)

    class Visitor(Phone):
        query_params = {}

        async def accept(self):
            self.gone = asyncio.Event()

        async def receive(self):
            await self.gone.wait()
            return {"type": "websocket.disconnect"}

    async def visit():
        room, phones = AudienceHub(), [Visitor("ok"), Visitor("ok")]
        visits = [asyncio.create_task(room.serve(p)) for p in phones]
        await asyncio.sleep(0.2)
        phones[1].how = "stuck"
        await asyncio.sleep(0.3)
        assert [p.closed for p in phones] == [None, 1011] and room.clients == {phones[0]}
        for p in phones:
            p.gone.set()
        await asyncio.gather(*visits)
        await asyncio.sleep(0)
        assert not room.clients and len(asyncio.all_tasks()) == 1
        heard = len(phones[0].got)
        await asyncio.sleep(0.2)
        assert heard > 5 and len(phones[0].got) == heard

    asyncio.run(visit())


ID = "0b7f7c5e-3a52-4c0e-9d6b-2f1f0f4f9a11"   # 화면이 만드는 번호의 모양


def test_phone_that_comes_back_takes_its_own_seat(monkeypatch):
    """말없이 죽은 연결은 엔진이 40초쯤 뒤에야 안다. 같은 휴대폰이 다시 붙으면 예전 연결을 닫고 그 자리를 준다. 정원이 차 있어도 된다."""
    monkeypatch.setenv("HELPER_AUDIENCE_MAX", "2")
    with TestClient(srv.app) as client, client.websocket_connect("/audience?phone=" + "b" * 32) as other:
        with client.websocket_connect(f"/audience?phone={ID}") as dead, client.websocket_connect(f"/audience?phone={ID}") as back:
            assert [back.receive_json()["type"] for _ in range(2)] == ["link.ping", "audience.subtitle"]
            while (last := dead.receive())["type"] == "websocket.send":
                pass
            assert last["code"] == 1000 and len(hub.clients) == 2 == len(hub.phones)
            with client.websocket_connect("/audience?phone=" + "c" * 32) as third:    # 남의 자리는 못 가져감
                assert third.receive()["code"] == 4429
            dead.close()                                                             # 예전 연결의 뒷정리가 지금 연결의 번호를 지우면 안 된다
            time.sleep(0.1)
            with client.websocket_connect(f"/audience?phone={ID}") as twice:          # 또 죽었다 붙음
                twice.receive_json()
                while (last := back.receive())["type"] == "websocket.send":
                    pass
                assert last["code"] == 1000 and len(hub.clients) == 2 == len(hub.phones)
        with client.websocket_connect(f"/audience?phone={ID}") as again:                # 떠난 뒤에도 자리는 하나
            again.receive_json()
            assert len(hub.clients) == 2
    assert not hub.clients and not hub.phones


@pytest.mark.parametrize("query", ["", "?phone=", "?phone=short", "?phone=" + "a" * 65, "?phone=" + "가" * 20, "?phone=" + "a" * 20 + "%0A"])
def test_phone_without_a_proper_number_is_counted_as_before(query):
    """번호가 없는 예전 화면이나 모양이 다른 번호는 연결마다 한 자리이고, 서로 닫지 않는다."""
    with TestClient(srv.app) as client, client.websocket_connect("/audience" + query) as one, client.websocket_connect("/audience" + query) as two:
        for ws in (one, two):
            assert [ws.receive_json()["type"] for _ in range(2)] == ["link.ping", "audience.subtitle"]
        assert len(hub.clients) == 2 and not hub.phones
