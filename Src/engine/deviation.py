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

먼저 약한 알림 (12/2, 오퍼레이터가 애드리브를 놓치지 않게 해 달라고 함)
- 대본과 안 맞는 말이 이탈 알림 기준(2초)보다 먼저 early_after 초(0.8초, 안 맞는 결과 두 번) 이어지면 약한 알림(soft,
  화면 '확인 필요')을 먼저 보낸다. 계속 이어져 기준이 차면 같은 since 로 이탈 알림을 보내고(화면은 덮어씀), 그 전에
  대본으로 돌아오면 약한 복귀 알림. 이탈 알림의 시각 · 내용은 예전과 같아서 강한 알림이 늘지 않는다
- 결과가 드물면(최근 결과 간격 중앙값 slow_gap 2초 이상, whisper 3초 조각을 3초마다) 결과 하나가 이미 3초 분량이라
  안 맞는 결과 한 번에 약한 알림. 예전에는 안 맞는 결과가 두 번(6초) 나와야 해서 한 줄짜리 애드리브는 거의 못 잡았음
- 첫 줄을 맞추기 전, 노래 구간, 먼 줄 후보를 확인하는 중(pending)인 결과에서는 내지 않는다
- early_after 는 처음 1초로 넣었다가 0.8초로 (12/2 밤): 결과가 1초마다라 두 번째 안 맞는 결과가 0.9몇 초 만에 오면
  기준에 못 미쳐 한 박자 밀렸음 (힌트까지 지운 1차 실시간 기록에서 3.3초에 떴어야 할 알림이 5.1초 이탈 알림으로).
  저장 기록 2차 1줄 알림까지 중앙 4.2 → 3.9초, 원래 기록 잘못된 약한 알림 320분에 +1건
- 먼저 보낸 약한 알림 뒤 early_ttl(5초) 동안 안 맞는 말이 없으면 약한 복귀로 닫는다. 위치 맞추기 · 알림 닫기
  (engine/pipeline.py jump_to, dismiss)도 먼저 보낸 약한 알림을 다룬다. 안 그러면 화면 카드와 자동 넘기기 멈춤이 남았음
- 설정은 .env 의 HELPER_DETECT 로 덮어쓸 수 있다 (예: early_after_sec=0,slow_gap_sec=0 이면 12/2 전과 같음)
- 12/2 대본 삭제 시험 (저장 기록, 1차 · 2차 공식 대본, 대사 1줄 / 이어진 2줄 지움, 찾음은 약한 알림 포함):
  chirp 2차 1줄 15 → 18/23, 2줄 20 → 22/22, 1차 2줄 6 → 8/8, 알림까지 중앙 약 1초 빨라짐 (4.8 → 4.2초)
  whisper 2차 1줄 3 → 15/23, 2줄 11 → 20/22, 1차 1줄 2 → 6/10, 2줄 5 → 7/8, 알림까지 중앙 5.9 → 4.2초
  강한 알림은 찾음 · 잘못된 알림 모두 그대로. 약한 잘못된 알림은 저장 기록 전부에서 chirp 등 62벌(320분) 40 → 49건,
  whisper 등 92벌(471분) 32 → 150건 (지금 whisper 설정 기록은 1차 3.5분 +1, 2차 5.9분 +1, 예전 2차 16.6분 +5)
- 12/3 더함 (약한 알림만 더하고 이탈 알림 길은 그대로):
  extra_jamo: 결과가 1초마다여도 안 맞는 결과 한 번의 글자 중 근처 대본으로 설명 안 되는 가장 긴 구간(Step.extra, 추적기가
  맞은 자리 주변과 견줘 셈)이 14자모 이상이면 먼저 약한 알림. 한 줄짜리 애드리브는 안 맞는 결과가 두 번 나오기 전에 끝나는 일이 많았음
  song_long_jamo: 노래 구간에서 가사와 안 비슷한 긴 말(18자모 이상)이 두 번 이어지면 song_after(4초)를 안 기다리고 노래 구간
  약한 알림. 짧은 엉뚱한 가사(노래를 잘못 알아들음)는 그대로 4초. 결과가 드물면(whisper) 안 봄 (켜도 찾음은 그대로)
  저장 기록 239벌에서 켜기 전후 이탈 알림의 시각 · 유형 · since · 복귀 큐가 같음
  힌트까지 지운 실시간 기록(chirp 대본 지움 8벌 37건 + 애드리브 소리를 끼운 녹음 2벌 9건, 61분): 찾음 29 → 34/46, 강한 알림으로
  찾음 17 그대로, 끝나기 전 21 → 25, 첫 알림까지 중앙 4.1 → 3.6초. 노래 줄 위 5 → 10/14 (7.2 → 3.9초), 대사 줄 위 24/32 그대로
  (4.0 → 3.6초). 정답 밖 알림 약한 2 · 강한 1 그대로. 늘어난 찾음 5건은 song_long_jamo 몫이고, extra_jamo 만으로는 대사 줄 위
  첫 알림이 0.4초 빨라짐 (계획한 0.5초에 조금 못 미침). 약한 알림만 바꾸고 정답 밖 알림이 안 늘어서 켜 둠
  저장 기록 대본 삭제 시험 chirp 2차 1줄 대사 18 → 19/23, 노래 옆 1 → 3/7, 1차 1줄 2 → 5/10, whisper 는 그대로.
  약한 잘못된 알림: 빠른 결과 기록 62벌(320분) 51 → 56건, 느린 92벌 156 그대로, 강한 48 · 60 그대로
  extra_jamo 12 는 찾음 · 끝나기 전이 14 와 같고 첫 알림이 조금 빠르지만, 실시간 새 기록에 잘못된 약한 알림 +2 (2차 같은 녹음
  같은 자리), 저장 기록 62벌 +19 (대부분 예전 3초 조각 기록)라 14 로 정함
- 12/23 고침: early_after 를 결과가 온 시각이 아니라 소리 시각(조각 끝)으로 잰다. 인식 시간이 1 ~ 2초로 흔들려 소리로는 1초
  떨어진 안 맞는 결과 두 번이 0.5초 간격으로 오면 0.8초를 못 채워 약한 알림이 빠졌음. 이탈 알림 기준(2초)은 온 시각 그대로.
  실시간 기록 46건 찾음 34 → 35. 다만 도착 순서 운이 큼: 인식 시간만 섞어 30번 돌리면 평균 34.1 → 34.3. 저장 기록 263벌에서
  이탈 알림의 시각 · 유형 · since · 복귀 큐가 그대로이고, 이탈 없는 기록의 약한 잘못된 알림도 그대로 (빠른 71벌 361분 61건)
  대본으로 돌아온 뒤에 그 전의 안 맞는 결과 둘이 늦게 오면 약한 알림이 잠깐 떴다 닫혀서, 맞은 소리보다 앞선 말로는 두 번 규칙을
  안 씀 (위 숫자 모두 그대로). 설명 안 되는 긴 말 한 번(extra_jamo)까지 막으면 30번 섞기에서 3번이 1건씩 놓쳐 그쪽은 둠
- 12/23 해 봤지만 뺀 것: 대본에 없는 짧은 말 두 번에 약한 알림 (잘못된 약한 알림 61 → 74건, 10분당 2건 넘음),
  '말 있음(vad)인데 인식 글자 없음'을 근거로 쓰기 (이탈 없는 기록에서도 10분당 15 ~ 18번)
- 해 봤지만 뺀 것: 안 맞는 결과 한 번에 바로 이탈 알림 (whisper 강한 잘못된 알림 60 → 241건), chirp 이탈 기준 1초
  (강한 잘못된 알림 48 → 57건), whisper 약한 알림을 마지막으로 맞은 지 결과 두 개 안으로 좁히기 (잘못된 약한 알림
  150 → 134건이지만 2차 찾음도 1건씩 줄어 뺌)

이탈이 시작될 때는 유형을 아직 모른다. 화면(protocol.ts)은 시작 알림에도 유형이 필요해서
임시로 START_TYPE 을 보내고, 복귀 알림에 진짜 유형을 보낸다 (화면은 복귀 알림으로 덮어씀).
→ 화면에 '미정' 유형이 생기면 START_TYPE 만 바꾸면 된다.
"""
import logging
from collections import deque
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
    soft: bool = False       # 약한 알림 (줄 길이 초과, 노래 중 다른 말, 먼저 약한 알림). 화면은 '확인 필요'로 보여 줌


class DeviationDetector:
    def __init__(self, deviate_after_sec: float = 2.0, min_misses: int = 2, skip_min: int = 2, skip_max: int = 6,
                 skip_recent_sec: float = 10.0, repeat: bool = True, silence_sec: float = 4.0,
                 quiet_level: float = 0.1, song_score: float = 60.0, near_score: float = 70.0,
                 bounce_sec: float = 6.0, bounce_head: int = 6, keep_on_quiet: bool = True,
                 overrun_rate: float = 4.0, overrun_margin_sec: float = 4.0, song_after_sec: float = 4.0,
                 song_misses: int = 2, skip_confirm: bool = False, early_after_sec: float = 0.8, slow_gap_sec: float = 2.0,
                 early_ttl_sec: float = 5.0, extra_jamo: int = 14, song_long_jamo: int = 18):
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
        self.early_after_ms = int(early_after_sec * 1000)  # 먼저 약한 알림: 안 맞는 말이 이만큼 이어지면 '확인 필요' (0 = 안 씀)
        self.slow_gap_ms = int(slow_gap_sec * 1000)  # 결과 간격 중앙값이 이 이상이면(whisper 3초마다) 안 맞는 결과 한 번에 약한 알림 (0 = 안 씀)
        self.nows: deque[int] = deque(maxlen=9)  # 최근 갱신 시각 (결과 간격 재기)
        self.early_since: int | None = None      # 먼저 보낸 약한 알림의 since (이탈 알림으로 바뀌거나 복귀하면 None)
        self.early_ttl_ms = int(early_ttl_sec * 1000)   # 먼저 보낸 약한 알림 뒤 안 맞는 말이 이만큼 없으면 약한 복귀로 닫음 (0 = 안 닫음)
        self.early_last: int | None = None       # 먼저 보낸 약한 알림 뒤 마지막으로 안 맞는 말이 들린 시각
        self.extra_jamo = extra_jamo             # 결과가 1초마다일 때 안 맞는 결과 한 번이어도 대본으로 설명 안 되는 글자가 이만큼(자모) 넘으면 먼저 약한 알림 (0 = 안 씀)
        self.song_long_jamo = song_long_jamo     # 노래 구간: 이만큼(자모) 넘는 안 맞는 말이 두 번 이어지면 song_after 를 안 기다림 (0 = 안 씀)
        self.long_run = 0                        # 들은 말 중 안 맞는 긴 말(song_long_jamo 이상)이 이어진 수
        self.state = "normal"
        self.since: int | None = None            # 처음 안 맞기 시작한 시각
        self.since_audio = 0                     # 그 조각 소리의 끝 시각 (since 와 짝, 먼저 약한 알림이 씀)
        self.match_audio = 0                     # 맞은 결과 가운데 가장 뒤 소리의 끝 시각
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
        self.jump, self.match_audio = None, 0
        self.line_idx, self.line_heard_ms, self.overrun_dev, self.song_dev = idx, 0, False, False
        self.pending_skip = None
        self.early_since = self.early_last = None
        self.long_run = 0

    @property
    def soft_open(self) -> bool:
        """지금 이탈이 약한 알림으로 시작해 아직 약한 채인가 (줄 길이 초과 · 노래 중). 위치 맞추기의 복귀 알림에 씀."""
        return self.overrun_dev or self.song_dev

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

    def update(self, step: Step, idx: int, now_ms: int, hold: bool = False, audio_ms: int | None = None) -> Alert | None:
        """인식 결과 하나를 반영. idx = 이 단계 뒤 aligner.pos. hold = 노래 구간 등 알림 보류.
        audio_ms = 그 조각 소리의 끝 시각 (안 주면 now_ms 로 대신함)."""
        audio_ms = now_ms if audio_ms is None else audio_ms
        self.nows.append(now_ms)
        if step.heard:
            long = self.song_long_jamo and not step.matched and step.size >= self.song_long_jamo
            self.long_run = self.long_run + 1 if long else 0
        overrun = self._overrun(step, idx, now_ms, hold)
        if overrun:
            return overrun
        if step.matched:
            self.match_audio = max(self.match_audio, audio_ms)
            return self._matched(step, idx, now_ms, hold)

        if not step.heard:                      # 빈 결과 · 짧은 글자: 오래 이어지면 입력 없음
            expired = self._expire_early(step, now_ms)
            if expired:
                return expired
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
            return self._expire_early(step, now_ms)
        if self.deviating or self._near_miss(step):   # 인식이 조금 틀린 대사: 이탈 근거로 안 씀
            return None if self.deviating else self._expire_early(step, now_ms)
        if self.since is None:
            self.since, self.since_audio = now_ms, audio_ms
        self.misses += 1
        if self.early_since is not None:
            self.early_last = now_ms
        self._set("searching" if step.status == "lost" else "suspect")
        if self._due(now_ms, hold):
            return self._start(hold)
        if self.early_since is None and self._early(step, now_ms, hold, audio_ms):
            self.early_since, self.early_last = self.since, now_ms
            log.info("대본과 다른 말이 들림 (먼저 약한 알림, 이어지면 이탈 알림)")
            return Alert(START_TYPE, self.since, None, soft=True)
        return None

    def _expire_early(self, step: Step, now_ms: int) -> Alert | None:
        """먼저 보낸 약한 알림 뒤 early_ttl 동안 안 맞는 말이 없으면(조용해짐, 노래, 대본 비슷한 말) 약한 복귀로 닫는다.
        안 닫으면 화면 카드가 떠 있고 자동 넘기기가 멈춘 채로 남았음."""
        if (self.early_since is None or self.deviating or not self.early_ttl_ms or self.early_last is None
                or now_ms - self.early_last < self.early_ttl_ms):
            return None
        alert = Alert("adlib", self.early_since, step.cue.id, soft=True)
        self.early_since = self.early_last = None
        self.since, self.misses = None, 0
        log.info("먼저 보낸 약한 알림 뒤 안 맞는 말이 이어지지 않음: 약한 복귀로 닫음")
        return alert

    def _due(self, now_ms: int, hold: bool) -> bool:
        """이탈로 볼 만큼 안 맞는 말이 이어졌나. 노래 구간이면 더 오래 (song_after), 더 여러 번 (song_misses).
        노래 구간이어도 가사와 안 비슷한 긴 말(song_long_jamo)이 두 번 이어지면 song_after 를 안 기다림 (결과가 1초마다일 때)."""
        if hold:
            if (self.song_long_jamo and self.long_run >= 2 and self.misses >= 2 and not self._slow_gap()):
                return True
            return self.misses >= self.song_misses and now_ms - self.since >= self.song_after_ms
        return self.misses >= self.min_misses and now_ms - self.since >= self.after_ms

    def _early(self, step: Step, now_ms: int, hold: bool, audio_ms: int) -> bool:
        """먼저 약한 알림을 낼 만한가 (이탈 알림 기준보다 먼저). 대본대로 한 번이라도 맞은 뒤, 노래 구간 밖에서만.
        결과가 1초마다면 안 맞는 말이 min_misses 번, 소리 시각으로 early_after 초 이어질 때 (늦게 온 앞 조각도 있어 차이의 크기로.
        마지막으로 맞은 소리보다 앞선 말이 늦게 온 것이면 안 냄). 결과가 드물면(whisper 3초 조각을 3초마다)
        결과 하나가 이미 간격만큼의 말이라 안 맞는 결과 한 번으로 (먼 줄 후보를 확인하는 중인 결과는 빼고).
        결과가 1초마다여도 안 맞는 결과의 글자 중 대본으로 설명 안 되는 구간이 extra_jamo 넘으면 한 번으로."""
        if hold or self.last_match is None:
            return False
        gap = self._slow_gap()
        if gap:
            return step.status == "miss" and now_ms - self.since + gap >= self.after_ms
        if self.extra_jamo and step.status == "miss" and step.extra >= self.extra_jamo:
            return True                        # 한 번이어도 대본으로 설명 안 되는 말이 길게 들림
        if audio_ms < self.match_audio:        # 대본으로 돌아온 뒤에 늦게 온, 돌아오기 전의 말
            return False
        return (bool(self.early_after_ms) and self.misses >= self.min_misses
                and abs(audio_ms - self.since_audio) >= self.early_after_ms)

    def _slow_gap(self) -> int:
        """최근 결과 간격 중앙값(ms)이 slow_gap 이상이면 그 값, 아니면 0."""
        if not self.slow_gap_ms or len(self.nows) < 3:
            return 0
        ns = list(self.nows)
        gaps = sorted(b - a for a, b in zip(ns, ns[1:]) if b > a)
        g = gaps[len(gaps) // 2] if gaps else 0
        return g if g >= self.slow_gap_ms else 0

    def _start(self, hold: bool) -> Alert:
        if self.early_since is not None:        # 먼저 보낸 약한 알림을 이탈 알림으로 바꿈 (화면은 since 가 같은 알림을 덮어씀)
            self.since, self.early_since = self.early_since, None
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
        expected = int(syllables(step.cue.spoken) / self.overrun_rate * 1000)
        if self.line_heard_ms <= expected + self.overrun_margin_ms:
            return None
        self.overrun_dev = True
        self.since = now_ms - (self.line_heard_ms - expected)
        if self.early_since is not None:        # 먼저 보낸 약한 알림과 한 건으로
            self.since, self.early_since = self.early_since, None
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
            since = next(t for t in (self.early_since, self.since, self.last_match, now_ms) if t is not None)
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
        if self.early_since is not None:        # 먼저 보낸 약한 알림이 이탈 알림이 되기 전에 대본으로 돌아옴: 약한 복귀 알림
            if alert is None:
                alert = Alert("adlib", self.early_since, step.cue.id, soft=True)
            elif alert.since != self.early_since:
                alert = Alert(alert.deviation_type, self.early_since, alert.return_cue_id, alert.soft)
            self.early_since = None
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
