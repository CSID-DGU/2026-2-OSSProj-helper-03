"""⑤ 이탈 감지: 위치 추적 결과(Step)로 상태를 바꾸고, 이탈 시작 · 복귀 알림을 낸다.

상태 (detector.state, 바뀔 때 로그)
- normal    대본대로 진행 중
- suspect   방금 인식이 대본과 안 맞음 (아직 알림 없음). 현재 큐 근처와 꽤 비슷하면(인식이 조금 틀린 대사) 안 셈
- searching 위치 추적기가 놓쳐서 장면 범위를 다시 찾는 중 (아직 알림 없음)
- deviating 이탈 알림을 보냄, 대본으로 돌아오기를 기다림
- song      노래 구간 (가사는 인식이 약해서 알림 보류). 현재 큐가 가사이거나, 안 맞은 말이 가사와 꽤 비슷할 때
- no_input  말소리 · 소리가 없음. 이 동안은 알림을 보내지 않고, 쌓인 의심도 지운다

알림
- 대본과 안 맞는 말이 deviate_after 초(기본 2초, 11/30 3 → 2초) 이어지면 시작 알림, 다시 맞으면 복귀 알림.
  유형은 돌아온 위치로 정한다: 안 들린 대사를 skip_min 개 넘게 지나쳐 앞으로 → skip,
  이탈 전보다 뒤로 → repeat, 같은 자리 · 바로 다음 → adlib
- 이탈 없이 바로 건너뜀 (안 들린 대사 skip_min ~ skip_max 개를 지나쳐 이동) → skip 알림 하나 (복귀 큐 포함)
  그보다 크게 건너뛰거나, 마지막으로 맞은 지 skip_recent 초가 넘었으면 (인식이 놓친 것일 수 있음) 알림 없이 로그만
  skip_confirm: 다음에 맞은 위치가 그 자리거나 앞이면 그때 알림, 뒤(앞줄)로 돌아오면 취소. 추적기가 앞줄 끝무렵 다음
  줄들로 미리 뛰었다 돌아오는 것을 누락으로 알리지 않음 (11/30 대본 끼워 넣기 시험 정답 밖 알림 13 → 8건, 알림 약 1초 늦어짐)
  추적기가 짧은 조각으로 안 들린 줄을 건너뛰는 이동을 먼저 확인하게 되어(Aligner short_skip) 기본은 끔
- 이미 들었던 앞 대사로 되돌아감 (위치 추적기가 두 번 확인한 뒤로 이동) → repeat 알림 하나
  단, 추적기가 2큐 넘게 앞으로 간 뒤 bounce_sec 초 안에 돌아왔고, 돌아온 곳이 원래 줄의 중간(bounce_head 자모 넘게 뒤)이거나
  그 사이 줄이면 추적기가 짧은 말에 잘못 뛰었다가 바로잡은 것으로 보고 반복 알림을 내지 않는다.
  진짜 반복은 돌아간 줄을 처음부터 다시 말한다 (2차 데이터 잘못된 반복 2건, 이탈 녹음 B1 은 그대로 찾음)
  뛰기 전 줄에 처음부터가 아니라 중간으로 들어왔었으면(그 줄 앞부분은 아직 안 들음) 그 줄 처음으로 돌아와도 반복이
  아님 (11/30 2차 이탈 실시간 기록의 잘못된 반복 1건: 줄 중간으로 들어온 뒤 짧은 말에 3줄 뛰었다 줄 처음으로 돌아옴)

진짜 목소리 애드리브용 (11/30 대본 삭제 시험에서 8건 중 1건만 찾아서 더함. 기본은 꺼 둠)
- keep_on_quiet: 대본과 안 맞는 말이 min_misses 번 나온 뒤 빈 인식(음악, 쉼)이 끼어도, silence_sec 넘게 조용하지 않으면
  deviate_after 초가 지났을 때 이탈로 봄. 예전에는 안 맞는 말이 또 들려야만 다시 따졌음
- overrun_rate: 줄 길이 초과. 지금 줄(대사)을 초당 overrun_rate 음절로 말하는 시간보다 overrun_margin 초 넘게 말소리가
  이어지는데 다음 줄로 안 넘어가면 대본에 없는 말을 하는 것으로 보고 약한 이탈 알림(soft)을 냄. 글자가 앞뒤 줄과 비슷해서
  추적기가 맞은 것으로 보는 애드리브용. 같은 줄을 다시 맞춰도 끝나지 않고, 다음 줄로 넘어가야 복귀 알림
- song_after: 노래 구간(추적기가 가사 줄)에서도 가사와 안 비슷한 말이 song_misses 번, song_after 초 넘게 이어지면
  약한 알림. 노래 바로 뒤에 말하는 애드리브는 추적기가 아직 가사 줄에 있어서 예전에는 알림을 보류했음.
  가사와 비슷한 말(song_score)은 그대로 노래로 봄. 11/30 대본 삭제 시험에서 노래 옆 15 → 23/43건,
  이탈 없는 원본 기록의 잘못된 알림은 늘지 않음. 처음 3초로 넣었다가 배포본 확인에서 가사가 엉뚱하게 인식된
  노래 중에 약한 알림이 떠서 4초로 늘림 (노래 옆 24 → 23/40건)

이탈이 시작될 때는 유형을 아직 모른다. 화면(protocol.ts)은 시작 알림에도 유형이 필요해서
임시로 START_TYPE 을 보내고, 복귀 알림에 진짜 유형을 보낸다 (화면은 복귀 알림으로 덮어씀).
→ 화면에 '미정' 유형이 생기면 START_TYPE 만 바꾸면 된다.
"""
import logging
from dataclasses import dataclass

from .aligner import Step
from .cue_loader import syllables

log = logging.getLogger("helper.deviation")

START_TYPE = "adlib"
OVERRUN_STEP_MS = 2000   # 줄 길이 초과: 갱신 한 번에 세는 말소리 시간의 최대
STATES = ("normal", "suspect", "searching", "deviating", "song", "no_input")

# 1차(개선 전) 감지기와 거의 같게 동작하는 설정. 평가(eval/deviation_eval.py --baseline)에서 비교용
BASELINE = dict(deviate_after_sec=6.0, skip_min=0, repeat=False, silence_sec=0.0, song_score=0.0, near_score=0.0)


@dataclass
class Alert:
    deviation_type: str      # skip / repeat / adlib
    since: int               # 이탈 시작 시각 (epoch ms)
    return_cue_id: int | None
    soft: bool = False       # 약한 알림 (줄 길이 초과로만 의심). 화면은 '확인 필요'로 보여 줌


class DeviationDetector:
    def __init__(self, deviate_after_sec: float = 2.0, min_misses: int = 2, skip_min: int = 2, skip_max: int = 6,
                 skip_recent_sec: float = 10.0, repeat: bool = True, silence_sec: float = 4.0,
                 quiet_level: float = 0.1, song_score: float = 60.0, near_score: float = 70.0,
                 bounce_sec: float = 6.0, bounce_head: int = 6, keep_on_quiet: bool = True,
                 overrun_rate: float = 4.0, overrun_margin_sec: float = 4.0, song_after_sec: float = 4.0,
                 song_misses: int = 2, skip_confirm: bool = False):
        self.after_ms = int(deviate_after_sec * 1000)
        self.min_misses = min_misses
        self.skip_min = skip_min                 # 안 들린 대사를 이만큼 지나치면 누락 (0 = 누락 바로 알림 안 함)
        self.skip_max = skip_max                 # 이보다 많이 지나치면 바로 알림은 안 함 (추적기가 튄 것일 수 있음)
        self.skip_recent_ms = int(skip_recent_sec * 1000)  # 직전까지 대본대로 가고 있었을 때만 누락으로 봄
        self.repeat = repeat                     # 들었던 앞 대사로 되돌아가면 반복 알림
        self.silence_ms = int(silence_sec * 1000)  # 이만큼 말소리가 없으면 입력 없음 (0 = 안 씀)
        self.quiet_level = quiet_level           # tick() 음량이 이 아래면 조용함
        self.song_score = song_score             # 안 맞은 말이 가사와 이 점수 넘게 비슷하면 노래로 봄 (0 = 안 씀)
        self.near_score = near_score             # 안 맞은 말이 현재 · 다음 큐와 이만큼 비슷하면 이탈 근거로 안 씀 (0 = 안 씀)
        self.bounce_ms = int(bounce_sec * 1000)  # 앞으로 뛴 뒤 이 안에 원래 줄 중간 · 사이 줄로 돌아오면 반복 아님 (0 = 안 씀)
        self.bounce_head = bounce_head           # 원래 줄로 돌아왔을 때 줄 처음에서 이만큼(자모) 넘게 뒤면 줄 중간
        self.keep_on_quiet = keep_on_quiet       # 안 맞는 말 뒤 빈 인식이 끼어도 이탈 판단을 이어감
        self.overrun_rate = overrun_rate         # 줄 길이 초과: 초당 음절 (0 = 안 씀)
        self.overrun_margin_ms = int(overrun_margin_sec * 1000)
        self.song_after_ms = int(song_after_sec * 1000)   # 노래 구간: 가사와 안 비슷한 말이 이만큼 이어지면 약한 알림 (0 = 안 씀)
        self.song_misses = song_misses
        self.skip_confirm = skip_confirm         # 누락 알림을 다음에 맞은 위치로 확인한 뒤 냄 (미리 뛰었다 돌아오면 취소)
        self.state = "normal"
        self.since: int | None = None            # 처음 안 맞기 시작한 시각
        self.misses = 0
        self.last_idx = 0                        # 마지막으로 맞았던 위치 (aligner.items 순서)
        self.last_match: int | None = None       # 마지막으로 맞은 시각
        self.last_lyric = False                  # 마지막으로 맞은 큐가 가사였나
        self.last_heard: int | None = None       # 마지막으로 말소리가 들린 시각
        self.loud_at: int | None = None          # 마지막으로 소리가 있던 시각 (tick)
        self.jump: tuple[int, int] | None = None  # 2큐 넘게 앞으로 간 (시각, 뛰기 전 위치)
        self.entry_head = 0                       # 지금 줄에 처음 들어올 때 맞은 곳 (줄 처음에서 자모 몇 개 뒤)
        self.jump_head = 0                        # 뛰기 전 줄에 처음 들어올 때 맞은 곳
        self.line_idx: int | None = None         # 줄 길이 초과: 지금 줄, 그 줄에서 말소리가 들린 시간, 직전 갱신 시각
        self.line_heard_ms = 0
        self.prev_ms: int | None = None
        self.overrun_dev = False                  # 지금 이탈이 줄 길이 초과로 시작됨
        self.song_dev = False                     # 지금 이탈이 노래 구간에서 시작됨 (약한 알림)
        self.pending_skip: tuple[Alert, int] | None = None   # 확인을 기다리는 누락 알림 (알림, 그때 위치)

    @property
    def deviating(self) -> bool:
        return self.state == "deviating"

    def reset(self, idx: int = 0):
        self._set("normal")
        self.since, self.misses, self.last_idx, self.last_match, self.last_lyric = None, 0, idx, None, False
        self.jump = None
        self.line_idx, self.line_heard_ms, self.overrun_dev, self.song_dev = idx, 0, False, False
        self.pending_skip = None

    def _set(self, state: str):
        if state != self.state:
            level = logging.INFO if "deviating" in (state, self.state) or state == "searching" else logging.DEBUG
            log.log(level, "이탈 상태: %s → %s", self.state, state)
            self.state = state

    def _clear(self, state: str):
        """의심을 지우고 상태만 바꾼다 (이탈 중이면 그대로 둔다 — 복귀 알림을 기다림)."""
        if not self.deviating:
            self.since, self.misses = None, 0
            self._set(state)

    def update(self, step: Step, idx: int, now_ms: int, hold: bool = False) -> Alert | None:
        """인식 결과 하나를 반영. idx = 이 단계 뒤 aligner.pos. hold = 노래 구간 등 알림 보류."""
        overrun = self._overrun(step, idx, now_ms, hold)
        if overrun:
            return overrun
        if step.matched:
            return self._matched(step, idx, now_ms, hold)

        if not step.heard:                      # 빈 결과 · 짧은 글자: 오래 이어지면 입력 없음
            quiet_since = now_ms if self.last_heard is None else self.last_heard
            if self.silence_ms and now_ms - quiet_since >= self.silence_ms:
                self._clear("no_input")
            elif (self.keep_on_quiet and not self.deviating and self.since is not None
                  and (not hold or self.song_after_ms) and self._due(now_ms, hold)):
                return self._start(hold)        # 안 맞는 말 뒤에 빈 인식이 끼어도 이어서 셈
            return None
        self.last_heard = now_ms
        if self._song_like(step) or (hold and not self.song_after_ms):   # 노래: 안 맞아도 이탈 근거로 안 씀
            self._clear("song")
            return None
        if self.deviating or self._near_miss(step):   # 인식이 조금 틀린 대사: 이탈 근거로 안 씀
            return None
        if self.since is None:
            self.since = now_ms
        self.misses += 1
        self._set("searching" if step.status == "lost" else "suspect")
        if self._due(now_ms, hold):
            return self._start(hold)
        return None

    def _due(self, now_ms: int, hold: bool) -> bool:
        """이탈로 볼 만큼 안 맞는 말이 이어졌나. 노래 구간이면 더 오래 (song_after), 더 여러 번 (song_misses)."""
        if hold:
            return self.misses >= self.song_misses and now_ms - self.since >= self.song_after_ms
        return self.misses >= self.min_misses and now_ms - self.since >= self.after_ms

    def _start(self, hold: bool) -> Alert:
        self._set("deviating")
        self.pending_skip = None                # 확인 못 한 누락은 이탈 알림으로 대신함
        self.song_dev = hold                    # 노래 구간에서 시작한 이탈은 약한 알림 (복귀도 약한 알림)
        if hold:
            log.info("노래 구간에서 가사와 다른 말이 이어짐 (약한 이탈 알림)")
        return Alert(START_TYPE, self.since, None, soft=hold)

    def _overrun(self, step: Step, idx: int, now_ms: int, hold: bool) -> Alert | None:
        """줄 길이 초과: 같은 줄에서 말소리가 그 줄을 말하는 시간 + 여유보다 오래 이어지면 약한 이탈 알림."""
        # 갱신 사이가 벌어진 시간은 OVERRUN_STEP_MS 까지만 말한 시간으로 셈 (인식 결과는 1 ~ 1.5초마다 옴)
        dt = 0 if self.prev_ms is None else min(OVERRUN_STEP_MS, max(0, now_ms - self.prev_ms))
        self.prev_ms = now_ms
        if idx != self.line_idx:
            self.line_idx, self.line_heard_ms = idx, 0
        elif step.heard:
            self.line_heard_ms += dt
        if not self.overrun_rate or self.deviating or hold or step.cue.type != "dialogue":
            return None
        expected = int(syllables(step.cue.text) / self.overrun_rate * 1000)
        if self.line_heard_ms <= expected + self.overrun_margin_ms:
            return None
        self.overrun_dev = True
        self.since = now_ms - (self.line_heard_ms - expected)
        self._set("deviating")
        log.info("줄 길이 초과: #%s 를 %.1f초 넘게 말하는 중 (약한 이탈 알림)", step.cue.id, self.line_heard_ms / 1000)
        return Alert(START_TYPE, self.since, None, soft=True)

    def _near_miss(self, step: Step) -> bool:
        return (bool(self.near_score) and step.cand is not None and step.score >= self.near_score
                and 0 <= step.cand.order - step.cue.order <= 2)

    def _song_like(self, step: Step) -> bool:
        """추적기가 놓친 말이 가사와 꽤 비슷함 → 노래가 시작됐는데 아직 가사 큐로 못 옮긴 것으로 본다."""
        return (bool(self.song_score) and step.cand is not None and step.cand.type == "lyric"
                and step.score >= self.song_score)

    def _matched(self, step: Step, idx: int, now_ms: int, hold: bool) -> Alert | None:
        if self.deviating and self.overrun_dev and idx == self.last_idx:
            self.last_match = self.last_heard = now_ms   # 줄 길이 초과 이탈은 같은 줄을 다시 맞춰도 안 끝남 (다음 줄로 가야 복귀)
            return None
        pend = None
        if self.pending_skip:                   # 누락으로 본 이동 뒤 처음 맞은 위치: 그 자리거나 앞이면 알림, 뒤면 취소
            p_alert, p_idx = self.pending_skip
            self.pending_skip = None
            if idx >= p_idx:
                pend = p_alert
            else:
                log.info("누락으로 본 이동 뒤 앞줄로 돌아옴 (추적기가 미리 뛰었음): 누락 알림 취소")
        d = idx - self.last_idx
        skipped = self.skip_min and len(step.skipped) >= self.skip_min
        alert = None
        if self.jump and now_ms - self.jump[0] > self.bounce_ms:
            self.jump = None
        jump, bounce = self.jump, self._bounce(step, idx, d)
        if self.deviating:
            if self.skip_min:
                kind = "skip" if skipped else "repeat" if d < 0 or step.again else "adlib"
            else:                               # 1차 방식: 이동 거리만으로
                kind = "skip" if d >= 2 else "repeat" if d < 0 else "adlib"
            alert = Alert(kind, self.since, step.cue.id, soft=self.overrun_dev or self.song_dev)
            self.overrun_dev = self.song_dev = False
        elif not self.last_lyric:
            # 노래 구간에서 나올 때는 추적기가 따라잡느라 크게 움직이므로 누락 · 반복으로 보지 않는다.
            # 대사에서 안 들린 대사를 건너뛰어 노래 첫 줄로 간 것은 누락으로 본다
            since = next(t for t in (self.since, self.last_match, now_ms) if t is not None)
            recent = self.last_match is not None and now_ms - self.last_match <= self.skip_recent_ms
            if skipped and recent and len(step.skipped) <= self.skip_max:
                if self.skip_confirm:
                    self.pending_skip = (Alert("skip", since, step.cue.id), idx)
                else:
                    alert = Alert("skip", since, step.cue.id)
            elif skipped:
                log.info("큰 이동 %d큐 (안 들린 대사 %d개): 알림 없음", d, len(step.skipped))
            elif self.repeat and d <= 0 and step.again and not hold:   # 같은 줄에 머물러도 반복이 확인되면 (repeat_confirm)
                if bounce:
                    log.info("앞으로 뛰었다가 줄 중간 · 사이 줄로 돌아옴 (추적기 보정): 반복 알림 없음")
                else:
                    alert = Alert("repeat", since, step.cue.id)
        if bounce:
            self.jump = None
        elif self.bounce_ms and not self.deviating and d >= 2 and jump is None and self.last_match is not None:
            self.jump, self.jump_head = (now_ms, self.last_idx), self.entry_head
        if idx != self.last_idx:
            self.entry_head = step.head
        if pend:
            if alert:
                log.info("확인된 누락 #%s 와 새 알림이 겹침: 새 알림만 보냄", pend.return_cue_id)
            else:
                alert = pend
        if alert:
            log.info("이탈 %s: 복귀 #%s (%d큐 이동)", alert.deviation_type, alert.return_cue_id, d)
        self.since, self.misses, self.last_idx = None, 0, idx
        self.last_match = self.last_heard = now_ms
        self.last_lyric = step.cue.type == "lyric"
        self._set("song" if hold else "normal")
        return alert

    def _bounce(self, step: Step, idx: int, d: int) -> bool:
        """2큐 넘게 앞으로 간 뒤 bounce_sec 안에, 뛰기 전 줄의 중간이나 그 사이 줄로 돌아왔나 (추적기가 잘못 뛰었다 바로잡음)."""
        if not self.jump or self.deviating or d >= 0 or idx < self.jump[1]:
            return False
        return idx > self.jump[1] or step.head > self.bounce_head or self.jump_head > self.bounce_head

    def tick(self, now_ms: int, level: float):
        """상태 스레드에서 1초마다: 소리가 silence_sec 넘게 거의 없으면 입력 없음 (알림은 보내지 않는다)."""
        if level > self.quiet_level or self.loud_at is None:
            self.loud_at = now_ms
        elif self.silence_ms and now_ms - self.loud_at >= self.silence_ms:
            self._clear("no_input")
