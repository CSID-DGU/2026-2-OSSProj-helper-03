"""②~⑤ 연결: 오디오 → 음성인식 → 위치 추적 → 이탈 감지 → 화면 메시지.

스레드 3개로 돈다 (음성인식이 느려도 소리 재생 · 상태 보내기가 끊기지 않게).
- 재생: FileSource(녹음, 실제 시간 속도) 또는 MicSource(마이크)가 소리를 흘려보냄
- 인식: 조각 방식이면 chunk_sec 마다 최근 소리를 인식 / 스트리밍이면 결과가 올 때마다
- 상태: 1초마다 input.status (화면은 5초간 메시지가 없으면 '엔진 응답 없음')
대사 입력 테스트(TypedInput + TextSource)는 소리 · 음성인식 없이 화면이 보낸 글자를 인식 결과로 쓴다 (say).
"""
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np

from .aligner import Aligner
from .audio_input import FileSource, MicSource, TextSource
from .cue_loader import Cue, syllables
from .deviation import START_TYPE, DeviationDetector
from .protocol import deviation_alert, engine_error, input_status, position_update
from .stt import STTEngine

log = logging.getLogger("helper.pipeline")

MAX_SYLLABLES_PER_SEC = 12   # 이보다 빠르면 사람이 말한 게 아니라 환각으로 본다. 두 사람이 겹쳐 말하면
                             # 3초에 28~32음절도 나와서 8 → 10 (지어낸 결과는 3초에 44~52음절).
                             # 2.5초 조각(빠른 설정)에서는 겹쳐 말한 곳이 2.5초에 29~30음절이라 10 → 12. 저장 기록 44벌:
                             # 원본 잘못된 알림 8 → 6건, 이탈 감지 그대로. 힌트를 베낀 결과는 대부분 초당 14음절이 넘었다
STREAM_TAIL = 12             # 스트리밍 결과에서 정렬기에 넣을 최근 글자 수 (공백 제외)
FAIL_ALERT_AFTER = 3         # 음성인식 요청이 이만큼 연달아 실패하면 화면에 알림 (인터넷 끊김 · 키 만료 등)
LATE_KEEP_SEC = 3.0          # 뒤 조각보다 늦게 온 결과도 이만큼 안쪽 소리면 쓴다 (조각 1초 간격에서 늦은 결과를
                             # 버리지 않으면 정확도 +0~2.4점, 10/22 기록 재생)


class TypedInput(STTEngine):
    """대사 입력 테스트: 음성인식 대신 화면에서 친 글자를 인식 결과 한 번으로 쓴다 (Pipeline.say).
    녹음 · 마이크 · 음성인식 키 없이 실제 추적기 · 이탈 감지를 확인하는 용도."""
    key = label = "대사 입력"
    mode = "text"


def is_loud(seg: np.ndarray, db: float = -35.0, part: float = 0.5) -> bool:
    """조각 소리가 말소리만큼 컸나: 30ms 단위 소리 크기가 db(dBFS)를 넘는 비율이 part 이상.
    빈 인식 결과가 인식 끊김(소리 큼)인지 배우가 쉰 것(조용함)인지 가르는 데 쓴다 (원본 녹음 끊김 -21 ~ -24dBFS, 쉼 -40dBFS)."""
    n = len(seg) // 480 * 480
    if n == 0:
        return False
    f = np.asarray(seg[:n], dtype=np.float32).reshape(-1, 480)
    level = 20 * np.log10(np.sqrt((f * f).mean(axis=1)) + 1e-9)
    return bool((level > db).mean() >= part)


def implausible(text: str, prev: str, dur_sec: float) -> bool:
    """정렬기에 넣기 전 걸러내기: 너무 빠른 말 · 직전과 똑같은 글자 · 같은 말 3번 이상 반복."""
    if dur_sec and syllables(text) > MAX_SYLLABLES_PER_SEC * dur_sec:   # 숫자는 읽는 소리로 셈
        return True
    if text and text == prev:
        return True
    words = text.split()
    return any(words[i] == words[i + 1] == words[i + 2] for i in range(len(words) - 2))


class Pipeline:
    def __init__(self, cues: list[Cue], audio: np.ndarray | FileSource | MicSource | TextSource, stt: STTEngine,
                 emit: Callable[[dict], None], *,
                 hints: bool = True, chunk_sec: float = 3.0, hop_sec: float | None = None,
                 song_hop_sec: float | None = None,
                 deviate_after: float = 2.0,
                 speed: float = 1.0, song_segment: bool = True, stt_workers: int | None = None,
                 aligner_kw: dict | None = None, record: Callable[..., None] | None = None,
                 detector_kw: dict | None = None):
        self.aligner = Aligner(cues, **(aligner_kw or {}))
        self.cues = {c.id: c for c in cues}   # 전체 큐 (추적하지 않는 음향 · 암전 · 안내 포함. 송출 신호를 고를 때 유형을 봄)
        # 회차 기록 (engine/session_log.SessionLog). record(kind, **내용). 인식 스레드가 끝날 때 닫는다
        self.record = record or (lambda kind, **fields: None)
        # detector_kw = HELPER_DETECT (deviate_after_sec 를 거기 적으면 DEVIATE_AFTER_SEC 보다 먼저)
        self.detector = DeviationDetector(**{"deviate_after_sec": deviate_after, **(detector_kw or {})})
        if stt.mode == "text":           # 입력 사이 조용한 시간은 정상 → '입력 없음'으로 이탈 의심을 지우지 않음
            self.detector.silence_ms = 0
        # 녹음(ndarray)이면 파일 재생, 아니면 받은 소리 원천(MicSource 등)을 그대로 쓴다
        self.source = FileSource(audio, speed) if isinstance(audio, np.ndarray) else audio
        self.stt, self.emit = stt, emit
        self.hints, self.chunk_sec, self.speed = hints, chunk_sec, speed
        self.hop_sec = hop_sec or chunk_sec    # 조각을 보내는 간격. chunk_sec 보다 짧으면 겹쳐 보냄
        # 노래 구간 간격 (HELPER_SONG_HOP_SEC, 기본 끔): 추적 위치가 가사 줄이면 이 간격으로만 보내 인식 비용을 줄인다.
        # 12/3 회의 (노래에는 애드리브가 없음). 저장 기록 모의 계산 (개발/results/song_hop_1207): 2초면 요청 21~25% 줄고
        # ±1큐는 1차 -1.4~-2.1점 · 받아쓰기 녹음 그대로, 노래 뒤 첫 대사 도달이 받아쓰기 녹음에서 1초 늦음. 3초는 1차 가사 -11점
        self.song_hop_sec = song_hop_sec if song_hop_sec and song_hop_sec > self.hop_sec else None
        self.workers = max(1, stt_workers or stt.workers)   # 동시에 보내는 인식 요청 수 (없으면 엔진 기본값)
        self.song_segment = song_segment
        self.stopped = threading.Event()
        # 음성인식 중인지 (화면의 '음성인식 멈추기', listen.set). 멈추면 소리는 받되 인식 요청을 보내지 않는다 (요금 없음)
        self.listening = threading.Event()
        self.listening.set()
        self.lock = threading.Lock()
        self.fail_streak = 0            # 연달아 실패한 음성인식 요청 수
        self.threads: list[threading.Thread] = []
        self.prev_text = ""
        # 마지막 결과의 지연과 마지막 이동의 지나간 줄: 앞당긴 줄(_lead)을 보낼 때 화면의 '지연' · 지나간 줄 칸이 비지 않게 같이 보냄
        self.latency_ms, self.passed = 0.0, []

    # ── 시작 · 종료 ──────────────────────────────────────────
    def start(self):
        if self.stt.mode == "chunk":
            targets = [self.source.run, self._chunk_loop]
        elif self.stt.mode == "stream":
            targets = [self._stream_loop]
        else:                            # 대사 입력: 글자는 say() 로 들어온다
            targets = []
        targets.append(self._heartbeat_loop)
        for fn in targets:
            th = threading.Thread(target=fn, name=f"helper-{fn.__name__}", daemon=True)
            th.start()
            self.threads.append(th)
        log.info("회차 시작: %s, 소리 %.1f초, 추적 큐 %d개", self.stt.label, self.source.duration,
                 len(self.aligner.items))

    def stop(self):
        if self.stt.mode == "text" and not self.stopped.is_set():
            self._finish()               # 인식 스레드가 없으니 회차 기록은 여기서 닫는다
        self.stopped.set()
        self.source.stop()

    def set_listening(self, on: bool):
        """음성인식 멈춤 / 다시 듣기 (오퍼레이터 버튼). 브라우저 소리는 화면이 보내기를 멈추고, 서버 마이크 · 녹음 파일은
        여기서 인식 요청을 멈춘다. 스트리밍 엔진은 받은 결과만 버린다 (요청은 계속, 지금 배포 · 로컬 기본은 조각 방식)."""
        if on == self.listening.is_set():
            return
        with self.lock:
            (self.listening.set if on else self.listening.clear)()
            det = self.detector
            # 멈출 때 열려 있던 이탈 · 먼저 보낸 약한 알림은 닫는다 (멈춘 동안 결과가 안 와서 화면 카드가 계속 떠 있었음).
            # 정말 돌아온 것은 아니라 약한 복귀로 (화면이 복귀 강조 · 추천 고정을 안 함)
            since = det.since if det.deviating else det.early_since
            # 멈출 때와 다시 켤 때 모두 이탈 판단을 지금 위치에서 다시 시작 (멈춘 동안 흐른 시간을 이탈 · 줄 길이 초과로 세지 않게)
            det.reset(self.aligner.pos)
            self.aligner.lead_at = None        # 멈춘 동안 흐른 시간으로 앞당기지 않게 (다시 들은 뒤부터)
            cue = self.aligner.current
        if not on and since is not None:
            self.emit(deviation_alert(START_TYPE, since, cue.id, True))
        self.record("listen", on=on, t=round(self.source.now_audio(), 3))
        log.info("음성인식 %s", "다시 켬" if on else "멈춤")

    def say(self, text: str):
        """대사 입력 테스트: 친 글자를 음성인식 결과 한 번으로 보고 추적한다 (input=text 회차만).
        걸러내기(너무 빠름 · 직전과 같음)는 하지 않는다 — 같은 대사를 다시 쳐서 반복을 시험할 수 있게."""
        if self.stt.mode != "text":
            raise ValueError("대사 입력은 input=text 회차에서만 받는다")
        if not self.listening.is_set():
            return
        now = self.source.now_audio()
        self.source.said()
        self.record("stt", chunk_start=round(now, 3), chunk_end=round(now, 3), text=text, typed=True)
        self._handle(text, now, text)

    def jump_to(self, cue_id: int) -> bool:
        """오퍼레이터 위치 맞추기 (화면에서 대본 줄 클릭 · 이전/다음): 추적 위치를 이 큐로 옮기고
        (추적 대상이 아닌 큐면 그 앞 추적 큐), 이탈 판단도 여기서 다시 시작한다. 송출이 아니라 추정 위치만 고친다."""
        with self.lock:
            if not self.aligner.jump_to(cue_id):
                return False
            det = self.detector
            # 이탈 중이었거나 먼저 약한 알림을 보낸 뒤면 맞춘 곳을 복귀로 알린다 (화면 알림 카드가 닫히고 자동 넘기기가 다시 돔)
            since, soft = (det.since, det.soft_open) if det.deviating else (det.early_since, True)
            det.reset(self.aligner.pos)
            cue = self.aligner.current
        self.emit(position_update(cue.id, 1.0, 0, ""))
        if since is not None and self.listening.is_set():   # 멈춤 중이면 열린 알림이 없음 (멈출 때 닫음)
            self.emit(deviation_alert(START_TYPE, since, cue.id, soft))
        self.record("jump", t=round(self.source.now_audio(), 3), cue=cue.id, requested=cue_id)
        log.info("위치 맞추기: #%s", cue.id)
        return True

    def dismiss(self, since: int) -> bool:
        """오퍼레이터가 이탈 알림을 잘못된 알림으로 닫음: 그 이탈이 아직 이어지는 중이면 이탈 판단을 지금 위치에서
        다시 시작한다 (복귀 알림은 안 보냄. 화면은 그 알림을 숨김). 회차 기록에 남겨서 실제 공연의 잘못된 알림을 셀 수 있게 함."""
        with self.lock:
            det = self.detector
            # 먼저 보낸 약한 알림을 닫은 것도: 이어지는 이탈은 새 since 로 다시 알린다 (화면은 닫은 since 의 알림을 숨김)
            active = (det.deviating and det.since == since) or det.early_since == since
            if active:
                det.reset(self.aligner.pos)
        self.record("dismiss", t=round(self.source.now_audio(), 3), since=since, active=active)
        log.info("오퍼레이터가 이탈 알림을 닫음%s", "" if active else " (이미 끝난 알림)")
        return active

    def join(self, timeout: float | None = None):
        for th in self.threads:
            th.join(timeout)

    @property
    def finished(self) -> bool:
        return self.source.done.is_set()

    # ── 공통 ────────────────────────────────────────────────
    def _segment(self) -> str:
        if self.song_segment and self.aligner.current.type == "lyric":
            return "song"
        return "dialogue"

    def _hint_cues(self) -> list[Cue]:
        if not self.hints:
            return []
        with self.lock:
            return self.aligner.hint_cues()

    def _hint_texts(self) -> list[str] | None:
        return [c.spoken for c in self._hint_cues() if c.spoken] or None

    def _handle(self, text: str, audio_end: float, transcript: str | None = None, start: float | None = None,
                loud: bool | None = None):
        """인식 글자 하나를 정렬기 · 이탈 감지에 넣고 화면 메시지를 보낸다. audio_end = 그 소리의 끝 시각."""
        with self.lock:
            before, at = self.aligner.shown, self.aligner.current
            # 걸러낸 글자(text 가 빈 것)도 원래 글자를 같이 넘긴다: 힌트 베끼기가 이어지면 화면 줄만 짐작해 옮김 (echo_pace)
            step = self.aligner.update(text, audio_end, start, loud, raw=transcript)
            shown = self.aligner.shown         # 화면 줄 (보통은 추적 위치 step.cue)
            conf = self.aligner.confidence     # 화면 줄을 믿을 만한 정도 (이번 글자의 맞춤 점수가 아님)
            lead = self._heard_line()
            song = self._segment() == "song"
            alert = self.detector.update(step, self.aligner.pos, int(time.time() * 1000), hold=song,
                                         audio_ms=int(audio_end * 1000))
        if step.heard or shown is not before:
            self.latency_ms = latency_ms = (self.source.now_audio() - audio_end) * 1000 / self.speed
            passed = [c.id for c in step.passed]
            if step.cue is not at:
                self.passed = passed
            # 짐작해 옮긴 화면 줄(echo_pace)은 인식 글자 없이 보낸다 (베낀 힌트 글자가 화면 인식 기록에 안 뜨게)
            self.emit(position_update(shown.id, conf, latency_ms, transcript or text if step.heard else "", passed, lead))
            self.record("step", t=round(audio_end, 3), status=step.status, cue=step.cue.id,
                        cand=step.cand.id if step.cand else None, score=round(step.score, 1), conf=round(conf, 2),
                        text=transcript or text, **({"passed": passed} if passed else {}),
                        **({"shown": shown.id} if shown is not step.cue else {}))
        # 멈춘 뒤 늦게 온 결과로는 알림을 안 냄. 다시 켤 때 이탈 판단을 새로 시작해서, 내면 닫을 수 없음 (카드가 남음)
        if alert and self.listening.is_set():
            log.info("이탈 알림: %s since=%d 복귀=%s%s", alert.deviation_type, alert.since, alert.return_cue_id,
                     " (약한 알림)" if alert.soft else "")
            self.emit(deviation_alert(alert.deviation_type, alert.since, alert.return_cue_id, alert.soft))
            self.record("alert", t=round(audio_end, 3), deviation_type=alert.deviation_type, since=alert.since,
                        return_cue_id=alert.return_cue_id, **({"soft": True} if alert.soft else {}))

    def _heard_line(self) -> tuple[int, float] | None:
        """화면 줄이 앞당긴 줄이면 (실제로 들은 줄, 그 줄의 신뢰도), 아니면 None. self.lock 을 쥔 채 부른다."""
        al = self.aligner
        return (al.current.id, al.heard_confidence) if al.leading else None

    def _lead(self):
        """결과가 드문 엔진(whisper)에서 화면 줄만 한 줄 앞으로 (Aligner.lead_pace, 기본 끔). 불확실로 보내서 자동 송출은 안 따라감.
        알림이 떠 있거나 음성인식을 멈춘 동안에는 새로 앞당기지 않는다. self.lock 을 쥔 채 부른다: 그사이 처리된 새 결과 ·
        위치 맞추기보다 늦게 도착해 화면을 되돌리지 않게."""
        det, now = self.detector, self.source.now_audio()
        if det.deviating or det.early_since is not None or not self.listening.is_set() or not self.aligner.lead(now):
            return
        cue = self.aligner.shown
        self.emit(position_update(cue.id, self.aligner.confidence, self.latency_ms, "", self.passed, self._heard_line()))
        self.record("lead", t=round(now, 3), cue=self.aligner.current.id, shown=cue.id)

    def _finish(self, **stats):
        """인식 스레드 끝: 회차 기록에 마지막 줄을 쓰고 닫는다."""
        self.record("end", **stats)
        close = getattr(self.record, "close", None)
        if close:
            close()

    def _heartbeat_loop(self):
        # 회차 종료(session.end)까지 계속 보낸다. 녹음이 끝난 뒤에는 '음향 입력 없음'(level 0)
        # → 멈추면 화면이 5초 뒤 '엔진 응답 없음'으로 오해한다
        while not self.stopped.is_set():
            ended = self.source.done.is_set()
            level = 0.0 if ended else self.source.level
            # 녹음 재생이면 재생 위치도 보낸다 (화면이 같은 녹음을 틀 때 맞추기용)
            audio_sec = self.source.now_audio() if isinstance(self.source, FileSource) and not ended else None
            with self.lock:
                seg = "dialogue" if ended else self._segment()
                self.detector.tick(int(time.time() * 1000), level)   # 오래 조용하면 '입력 없음' (알림 안 보냄)
                if not ended:
                    self._lead()
            self.emit(input_status(level, seg, audio_sec))
            self.stopped.wait(1.0)

    # ── 조각 방식 ────────────────────────────────────────────
    def _chunk_loop(self):
        """hop_sec 마다 최근 chunk_sec 소리를 인식 요청으로 보낸다. 요청은 동시에 최대 workers 개.

        - 대본 힌트는 요청을 보낼 때의 추적 위치로 만든다
        - 결과는 조각 순서대로 처리한다 (걸러내기 · 직전 글자 비교도 이 순서). 뒤 조각이 먼저 끝나면
          아직 안 끝난 앞 조각은 기다리지 않고 늦은 결과로 미뤘다가, 끝나는 대로 쓴다 → 느린 요청 하나가
          화면을 붙잡지 않으면서 그 글자도 버리지 않음 (LATE_KEEP_SEC 보다 오래된 것만 버림)
        - 요청이 다 차서 밀리면 지난 조각은 보내지 않고 최신 소리로 (지연이 쌓이지 않게)
        workers=1 이면 예전처럼 한 번에 하나씩: 결과를 처리한 뒤 다음 조각을 보낸다.
        """
        self.records: list[dict] = []   # 요청마다 chunk_start · chunk_end · text · proc_sec (+ error · late · late_used)
        self.stats = {"skipped": 0, "late": 0, "late_dropped": 0, "paused": 0}  # 밀려서 안 보낸 조각 · 늦게 온 결과 · 그중 버린 것 · 멈춤 중이라 안 보낸 조각
        self.newest = 0.0               # 처리한 조각 끝 시각 중 가장 늦은 것
        pool = ThreadPoolExecutor(self.workers, thread_name_prefix="helper-stt")
        pending: deque[tuple[dict, Future]] = deque()   # 보냈고 아직 처리 안 한 조각 (보낸 순서)
        late: list[tuple[dict, Future]] = []             # 뒤 조각보다 늦게 끝나 미뤄 둔 조각
        busy: list[Future] = []                          # 진행 중인 요청
        end = self.hop_sec if self.hop_sec < self.chunk_sec else self.chunk_sec
        try:
            while not self.stopped.is_set():
                busy = [f for f in busy if not f.done()]   # 먼저 세고 처리 → 여기서 끝난 결과는 아래서 처리됨
                self._collect(pending, late)               # (workers=1 이면 힌트가 늘 직전 결과까지 반영)
                now = self.source.now_audio()
                if now < end or len(busy) >= self.workers:
                    time.sleep(0.02)
                    continue
                behind = now - end
                if behind > self.hop_sec:   # 인식이 밀리면 지난 조각은 버리고 최신 소리로
                    n = int(behind // self.hop_sec)
                    end += n * self.hop_sec
                    self.stats["skipped"] += n
                if end > self.source.duration + 1e-6:
                    break
                if not self.listening.is_set():   # 음성인식 멈춤: 이 조각은 보내지 않는다
                    self.stats["paused"] += 1
                    end += self._next_hop()
                    continue
                hints = self._hint_cues()
                rec = {"chunk_start": max(0.0, end - self.chunk_sec), "chunk_end": end,
                       "hints": [c.id for c in hints]}
                seg = self.source.segment(rec["chunk_start"], end)
                fut = pool.submit(self._recognize, seg, [c.spoken for c in hints if c.spoken] or None, rec)
                self.records.append(rec)
                pending.append((rec, fut))
                busy.append(fut)
                end += self._next_hop()
            while (pending or late) and not self.stopped.is_set():   # 녹음 끝: 남은 결과까지 처리
                self._collect(pending, late)
                time.sleep(0.02)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            failed = sum("error" in r for r in self.records)
            log.info("인식 끝: 요청 %d, 밀려서 건너뜀 %d, 멈춤 중 안 보냄 %d, 늦게 옴 %d (그중 버림 %d), 실패 %d", len(self.records),
                     self.stats["skipped"], self.stats["paused"], self.stats["late"], self.stats["late_dropped"], failed)
            self._finish(sent=len(self.records), **self.stats, failed=failed)

    def _next_hop(self) -> float:
        """다음 조각까지 간격. 노래 구간 간격을 켜 두면 추적 위치가 가사 줄일 때만 그 간격 (끄면 늘 hop_sec)."""
        if self.song_hop_sec:
            with self.lock:
                if self.aligner.current.type == "lyric":
                    return self.song_hop_sec
        return self.hop_sec

    def _recognize(self, seg: np.ndarray, hints: list[str] | None, rec: dict) -> str:
        """인식 요청 하나 (작업 스레드). 실패는 건너뛰고 계속 (끊김은 로그로 남김)."""
        t0 = time.perf_counter()
        try:
            text = self.stt.transcribe(seg, hints)
        except Exception as ex:
            log.warning("인식 실패 (%.1fs): %s", rec["chunk_end"], ex)
            text, rec["error"] = "", str(ex)
            with self.lock:              # 작업 스레드 여러 개가 같이 센다
                self.fail_streak += 1
                alert = self.fail_streak == FAIL_ALERT_AFTER
            if alert and not self.stopped.is_set():   # 연달아 실패하면 한 번 알린다 (성공하면 다시 셈). 끝난 회차는 안 알림
                self.emit(engine_error(f"음성인식 요청이 {FAIL_ALERT_AFTER}번 연달아 실패했습니다 (인터넷 연결을 확인하세요. "
                                       f"돌아오면 다음 조각부터 다시 인식합니다): {ex}", "recognize"))
        else:
            with self.lock:
                self.fail_streak = 0
        rec.update(text=text, proc_sec=round(time.perf_counter() - t0, 3), loud=is_loud(seg),
                   **getattr(self.stt, "request_info", dict)())
        return text

    def _collect(self, pending: deque, late: list):
        """끝난 인식 결과를 조각 순서대로 처리. 뒤 조각이 먼저 끝났으면 앞의 안 끝난 조각은 늦은 결과로 미뤄 두고,
        끝나면 그때 쓴다 (가장 최근 조각보다 LATE_KEEP_SEC 넘게 앞선 소리면 버림)."""
        last = max((i for i, (_, f) in enumerate(pending) if f.done()), default=-1)
        for _ in range(last + 1):
            rec, fut = pending.popleft()
            if fut.done():
                self._use(rec, fut.result())
            else:
                rec["late"] = True
                self.stats["late"] += 1
                late.append((rec, fut))
        for item in [x for x in late if x[1].done()]:
            late.remove(item)
            rec, fut = item
            if self.newest - rec["chunk_end"] <= LATE_KEEP_SEC:
                rec["late_used"] = True
                self._use(rec, fut.result())
            else:
                self.stats["late_dropped"] += 1
                self.record("stt", **rec)      # 버린 결과도 회차 기록에는 남긴다

    def _use(self, rec: dict, raw: str):
        self.record("stt", **rec)
        text = "" if implausible(raw, self.prev_text, self.chunk_sec) else raw
        self.prev_text = raw
        self.newest = max(self.newest, rec["chunk_end"])
        self._handle(text, rec["chunk_end"], raw, rec["chunk_start"], rec.get("loud"))

    # ── 스트리밍 ────────────────────────────────────────────
    def _stream_loop(self):
        prev, last_feed = "", -1.0
        try:
            for ev in self.stt.stream(self.source.frames(), self._hint_texts if self.hints else None):
                if self.stopped.is_set():
                    break
                if not self.listening.is_set():   # 멈춤 중 결과는 버림
                    continue
                text, now = ev["text"], self.source.now_audio()
                if text == prev or (not ev["final"] and now - last_feed < 0.5):
                    continue
                prev, last_feed = text, now
                tail = "".join(text.split())[-STREAM_TAIL:]
                end = ev.get("audio_end")
                self._handle(tail, min(end, now) if end else now, text)
                if ev["final"]:
                    prev = ""
        except Exception as ex:
            log.warning("스트리밍 끊김: %s", ex)
            if not self.stopped.is_set():
                self.emit(engine_error(f"음성인식 스트리밍이 끊겼습니다: {ex}", "recognize"))
            self.record("error", error=str(ex))
        finally:
            self.source.done.set()
            self._finish()
        log.info("스트리밍 끝")
