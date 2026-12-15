"""Google Cloud Speech-to-Text V2.

- google        : 3초 조각 동기 인식. chirp_3(location us) + 대본 힌트가 1차 실험에서 가장 정확
- google_stream : 실시간 스트리밍. long(global) 은 중간 결과가 약 1초마다 와서 빠름
                  (chirp_3 스트리밍은 중간 결과가 없어 실시간에 부적합)
인증: 서비스 계정 키 JSON 경로를 GOOGLE_APPLICATION_CREDENTIALS 에 (역할: Cloud Speech 클라이언트)
      서버에 붙은 서비스 계정을 쓸 때(Cloud Run)는 GOOGLE_APPLICATION_CREDENTIALS 를 비우고 GOOGLE_CLOUD_PROJECT 만 적는다

대본 힌트 주의 (10/20 실험): 소리가 애매하면 chirp_3 가 힌트 문장을 그대로 결과로 내놓는다 (힌트 베끼기.
힌트 네 줄을 통째로 이어 붙인 결과도 나옴). boost 를 10 → 3 으로 낮춰도 결과가 똑같았고, 짧은 큐(5음절 미만)를
힌트에서 빼면 남은 힌트를 대신 베껴 이탈 감지가 9건 중 7 → 4 로 줄어서 둘 다 쓰지 않는다
힌트 없는 요청으로 베낀 글자 거르기 (11/19 실험, 이탈 녹음 2개 + 원본 녹음, 조각마다 힌트 있는 요청과 없는 요청을 같이 보냄):
힌트 문장이 그대로 들어 있는데 힌트 없는 결과로는 그 줄이 안 들린 것으로 나오면 그 줄 글자를 지워 봤다. 힌트 없는 결과는
실제로 말한 줄도 자주 놓쳐서(힌트 없는 결과만 쓰면 ±1큐 53 ~ 61%) 맞는 글자까지 지웠다. 힌트 없는 결과를 기다리면 ±1큐가
녹음마다 2 ~ 17점 떨어지고(86.8 → 70.2% 등) 도달 중앙이 0.5초 늦어졌으며 이탈 찾음은 8 → 7/9. 먼저 와 있을 때만 쓰면 비슷하거나
조금 나빴다. 같은 요청 2번 중 하나를 힌트 없이 보내면 먼저 온 답을 쓰는 이득(도달 약 0.4초)도 잃어서 쓰지 않는다

빠르기 (10/22 실험): chirp_3 한국어는 us · eu 에서만 된다 (asia-southeast1 은 "no longer generally available",
서울은 Speech 엔드포인트 없음, eu 는 us 보다 0.5초 느림). chirp_2(asia-southeast1)는 1초 빠르지만 정확도가
평균 10점 낮고 잘못된 알림이 많았다. us 의 처리 시간은 약 1초 / 2초로 갈려서, 같은 요청을 동시에 두 번 보내
먼저 온 답을 쓰면 느린 때 중앙 1.99 → 1.58초, 빠른 때 1.15 → 1.05초 (GOOGLE_STT_HEDGE=2, 인식 비용 2배)

기본값 (11/18 실시간 측정, #40): 3초 조각을 1.5초마다, 같은 요청 2번. 도달 지연은 '조각 대기 + 인식' 이 거의
전부인데(나머지 0.02초), 요청 1번이면 인식이 1.4~2.0초로 느린 때가 많아 도달 중앙 2.8~3.1초, 2번이면 인식 1.1초 ·
도달 2.6초 (원본 ±1큐 87~88 → 90.7%). 2.5초 조각을 1초마다 + 2번은 도달 2.0초 · 원본 94% 였지만 요청이 잦아
힌트 베끼기에 더 걸려서 이탈 감지가 9건 중 8 → 5건으로 줄어 기본값으로 쓰지 않았다 (3초를 1초마다는 대사 정확도
73~75%, 2초 조각은 64%). 요금은 요청마다 1초 단위로 올림이라 2.5초 조각도 3초로 청구된다.
US 엔드포인트 인식 요청 한도는 프로젝트당 분당 201번: 1.5초 간격 · 2번이면 회차 하나가 분당 80번이라 동시에 2회차까지
(배포본 1초 간격 · 2번은 분당 120번이라 2회차가 겹치면 둘 다 429). 429 가 오면 GOOGLE_STT_QUOTA_COOLDOWN_SEC(기본 60초)
동안 같은 요청을 1번만 보낸다 (회차 하나 분당 60번). 실패한 조각은 다시 보내지 않음 (다시 보내면 요청이 더 늘어남)

인터넷 끊김 (12/16): 요청을 모두 연결 하나로 보내서, 그 연결이 막히면 같은 요청 2번이 같이 막히고 인터넷이 돌아온 뒤에도
TCP 다시 보내기를 기다렸다. 복사본마다 다른 연결을 쓰고 연달아 실패한 연결은 새로 잇는다. 끊김을 흉내 낸 시험(6 ~ 40초,
9번)에서 돌아온 뒤 첫 결과까지 2.6 ~ 11.1 → 1.5 ~ 2.2초. 끊김이 없을 때 걸리는 시간은 같음 (80조각 평균 1.24 · 1.25초)
"""
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..audio_input import to_pcm16
from ..config import env, env_float, env_path
from .base import MissingConfig, STTEngine

log = logging.getLogger("helper.google")

# 대본 힌트(구문 세트)를 받는 모델. long 은 ko-KR 에서 400 "does not support speech_adaptation_boost"
HINT_MODELS = ("chirp_3", "short")

# 연결(gRPC 채널) 설정
# - use_local_subchannel_pool: 이게 없으면 같은 주소로 만든 채널들이 TCP 연결 하나를 같이 쓴다
# - reconnect_backoff: 연결 시도가 안 되면 2초 안에 다시 (기본값은 한 번 시도에 20초, 다시 시도까지 최대 120초 기다림)
CHANNEL_OPTIONS = [("grpc.use_local_subchannel_pool", 1), ("grpc.initial_reconnect_backoff_ms", 500),
                   ("grpc.min_reconnect_backoff_ms", 2000), ("grpc.max_reconnect_backoff_ms", 2000)]
LINE_FAILS = 2     # 한 연결에서 요청이 이만큼 연달아 응답이 없거나 끊기면 그 연결을 버리고 새로 만든다


def _is_stuck(ex: Exception) -> bool:
    """연결이 막히거나 끊긴 오류 (504 응답 없음, 503 연결 끊김). 새 연결로 바꿀지 정하는 데 쓴다."""
    return getattr(ex, "code", None) in (503, 504)


def _is_quota(ex: Exception) -> bool:
    """요청 한도 초과. google.api_core 의 ResourceExhausted 는 code 429, 글자는 '429 Quota exceeded ...'."""
    s = str(ex)
    return getattr(ex, "code", None) == 429 or s.startswith("429") or "Quota exceeded" in s


class GoogleEngine(STTEngine):
    key = "google"
    mode = "chunk"
    workers = 3    # chirp_3 는 요청당 1~2초(p95 2.2초)라 1.5초 간격이면 동시에 보내야 따라감
                   # (SpeechClient 는 gRPC 채널이라 스레드 사이에 같이 써도 됨)
    timeout = 5.0  # 요청 제한 시간(초). 몇 초 넘게 걸린 결과는 뒤 조각에 밀려 어차피 버리므로
                   # 오래 기다리지 않고 동시 요청 자리를 비운다 (실패 504 가 13.7초 걸린 적 있음)
    default_model, default_location = "chirp_3", "us"
    chunk_sec, hop_sec = 3.0, 1.5   # 3초 조각을 1.5초마다 (겹쳐 보내면 대사가 조각 경계에 덜 잘림)
    hedge = 2      # 같은 요청을 동시에 몇 번 보낼지 (GOOGLE_STT_HEDGE). 2 면 먼저 온 답을 쓴다 (인식 비용 2배)
    quota_cooldown_sec = 60.0   # 요청 한도(429)에 걸리면 이 시간 동안 같은 요청을 1번만 (GOOGLE_STT_QUOTA_COOLDOWN_SEC, 0 이면 끔)

    def __init__(self):
        self.cred = env_path("GOOGLE_APPLICATION_CREDENTIALS")
        self.project = env("GOOGLE_CLOUD_PROJECT")
        self.model = env("GOOGLE_STT_MODEL", self.default_model)
        self.location = env("GOOGLE_STT_LOCATION", self.default_location)
        self.hedge = max(1, int(env("GOOGLE_STT_HEDGE") or self.hedge))
        self.quota_cooldown_sec = env_float("GOOGLE_STT_QUOTA_COOLDOWN_SEC", self.quota_cooldown_sec)
        self.label = f"{self.key}-{self.model}" + (f"x{self.hedge}" if self.hedge > 1 else "")
        self.client = None                # 첫 번째 연결. 같은 요청의 k 번째 복사본은 lines[k] 로 보낸다 (없으면 client)
        self.lines: list = []
        self._connect = None              # 새 연결 만들기 (setup 에서)
        self._line_fails: dict[int, int] = {}   # 연결마다 연달아 실패한 수
        self._line_lock = threading.Lock()
        self._pool: ThreadPoolExecutor | None = None
        self._local = threading.local()   # 스레드별 마지막 요청 기록 (request_info)
        self.clock = time.monotonic       # 시험에서 바꿔 끼움
        self._quota_lock = threading.Lock()
        self._single_until: float | None = None   # 이 시각(clock)까지 같은 요청을 1번만 보냄. None 이면 평소대로

    def check(self):
        if self.cred is None and self.project:
            # 키 파일 없이 서버에 붙은 서비스 계정을 쓴다 (Cloud Run 등). 프로젝트는 꼭 적어야 함
            return
        if not self.cred or not self.cred.exists():
            raise MissingConfig(f"GOOGLE_APPLICATION_CREDENTIALS 키 파일이 없음: {self.cred}")
        if not self.project:
            self.project = json.loads(self.cred.read_text(encoding="utf-8")).get("project_id", "")
        if not self.project:
            raise MissingConfig("GOOGLE_CLOUD_PROJECT 를 정할 수 없음")

    def setup(self):
        import google.auth
        from google.auth.transport.requests import Request
        from google.cloud.speech_v2 import SpeechClient
        from google.cloud.speech_v2.services.speech.transports import SpeechGrpcTransport
        from google.cloud.speech_v2.types import cloud_speech

        if self.cred is not None:
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(self.cred)
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if hasattr(creds, "with_always_use_jwt_access"):   # 키 파일: 토큰을 노트북에서 만든다 (인터넷 안 씀)
            creds = creds.with_always_use_jwt_access(True)
            # 미리 한 번 만들어 모든 연결이 같이 쓴다. 첫 토큰을 요청 여러 개가 동시에 만들면 라이브러리 오류로 요청이 실패했음
            creds.refresh(Request())
        host = "speech.googleapis.com" if self.location == "global" else f"{self.location}-speech.googleapis.com"

        def channel(target, **kw):
            kw.update(credentials=creds, options=[*(kw.get("options") or []), *CHANNEL_OPTIONS])
            return SpeechGrpcTransport.create_channel(target, **kw)

        self._connect = lambda: SpeechClient(
            transport=SpeechGrpcTransport(host=host, credentials=creds, channel=channel))
        self.lines = [self._connect() for _ in range(self.hedge)]
        self.client = self.lines[0]
        self.cs = cloud_speech
        self.recognizer = f"projects/{self.project}/locations/{self.location}/recognizers/_"

    def _config(self, hints=None):
        cs = self.cs
        cfg = cs.RecognitionConfig(
            explicit_decoding_config=cs.ExplicitDecodingConfig(
                encoding=cs.ExplicitDecodingConfig.AudioEncoding.LINEAR16,
                sample_rate_hertz=16000, audio_channel_count=1),
            language_codes=["ko-KR"], model=self.model)
        if hints and self.model in HINT_MODELS:
            phrases = [cs.PhraseSet.Phrase(value=p, boost=10) for p in _short_phrases(hints)]
            cfg.adaptation = cs.SpeechAdaptation(phrase_sets=[
                cs.SpeechAdaptation.AdaptationPhraseSet(inline_phrase_set=cs.PhraseSet(phrases=phrases))])
        return cfg

    def transcribe(self, audio, hints=None):
        req = self.cs.RecognizeRequest(recognizer=self.recognizer, config=self._config(hints),
                                       content=to_pcm16(audio))
        n = self._copies()
        if n > 1:
            res = self._first(req, n)
        else:
            if n < self.hedge:            # 요청 한도 때문에 줄인 요청 (요청 기록에 남김)
                self._local.info = {"quota_single": True}
            res = self._recognize(req)
        return " ".join(r.alternatives[0].transcript.strip() for r in res.results if r.alternatives).strip()

    def _recognize(self, req, k: int = 0):
        """요청 하나를 k 번째 연결로 보낸다."""
        client = self.lines[k] if k < len(self.lines) else self.client
        try:
            res = client.recognize(request=req, timeout=self.timeout)
        except Exception as ex:
            if _is_quota(ex):
                self._quota_hit()
            elif _is_stuck(ex):
                self._line_failed(k, client)
            raise
        self._line_fails.pop(k, None)
        return res

    def _line_failed(self, k: int, client):
        """연결 k 가 LINE_FAILS 번 연달아 실패하면 새 연결로 바꾼다. 인터넷이 잠깐 끊기면 쓰던 TCP 연결은 다시 보내기 간격이
        두 배씩 늘어서, 인터넷이 돌아온 뒤에도 수십 초 막혀 있었다 (12/15 와이파이 녹화: 윈도우가 그 연결을 끊자마자 다음 요청이 성공)."""
        with self._line_lock:
            if self._connect is None or k >= len(self.lines) or self.lines[k] is not client:
                return                        # 이미 다른 요청이 바꿈 (예전 연결로 보낸 요청이 늦게 실패한 것)
            self._line_fails[k] = self._line_fails.get(k, 0) + 1
            if self._line_fails[k] < LINE_FAILS:
                return
            self._line_fails.pop(k)
            self.lines[k] = self._connect()   # 예전 연결은 남은 요청이 끝나면 저절로 닫힌다
            if k == 0:
                self.client = self.lines[0]
        log.info("음성인식 연결 %d 이 막혀서 새로 이음", k + 1)

    def _copies(self) -> int:
        """이번 요청을 몇 번 보낼지. 요청 한도에 걸린 뒤 쉬는 동안은 1번, 지나면 hedge 로 돌아간다."""
        if self.hedge == 1:
            return 1
        with self._quota_lock:            # 인식 요청은 여러 스레드에서 동시에 옴
            if self._single_until is None:
                return self.hedge
            if self.clock() < self._single_until:
                return 1
            self._single_until = None
        log.info("요청 한도 쉼 끝: 같은 요청을 다시 %d번 보냄", self.hedge)
        return self.hedge

    def _quota_hit(self):
        """429 를 받음: quota_cooldown_sec 동안 같은 요청을 1번만. 쉬는 중에 또 오면 그때부터 다시 센다."""
        if self.hedge == 1 or self.quota_cooldown_sec <= 0:
            return
        with self._quota_lock:
            start = self._single_until is None
            self._single_until = self.clock() + self.quota_cooldown_sec
        if start:
            log.info("요청 한도(429)에 걸림: %g초 동안 같은 요청을 %d번 대신 1번만 보냄", self.quota_cooldown_sec, self.hedge)

    def _first(self, req, n):
        """같은 요청을 n 번 동시에 보내 먼저 성공한 답을 쓴다. 나머지는 끝날 때까지 두고 결과는 버린다."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(32, thread_name_prefix="google-hedge")
        t0 = time.perf_counter()
        times: list[float] = []           # 복사본마다 걸린 시간 (늦게 끝난 것은 나중에 채워짐)

        def call(k):
            try:
                return self._recognize(req, k)   # 복사본마다 다른 연결 (하나가 막혀도 다른 쪽 답을 씀)
            finally:
                times.append(round(time.perf_counter() - t0, 3))

        self._local.info = {"copies": times}
        err = None
        for fut in as_completed([self._pool.submit(call, k) for k in range(n)]):
            try:
                return fut.result()
            except Exception as ex:      # 하나가 실패해도 다른 복사본을 기다린다
                err = ex
        raise err

    def request_info(self):
        info, self._local.info = getattr(self._local, "info", None), None
        return info or {}


class GoogleStreamEngine(GoogleEngine):
    key = "google_stream"
    mode = "stream"
    default_model, default_location = "long", "global"
    hedge = 1      # 스트리밍은 같은 요청 여러 번 보내기를 쓰지 않음

    def stream(self, frames, hints_fn=None):
        cs = self.cs
        cfg = cs.StreamingRecognitionConfig(
            config=self._config(hints_fn() if hints_fn else None),
            streaming_features=cs.StreamingRecognitionFeatures(interim_results=True))

        def reqs():
            yield cs.StreamingRecognizeRequest(recognizer=self.recognizer, streaming_config=cfg)
            for f in frames:
                yield cs.StreamingRecognizeRequest(audio=f)

        for resp in self.client.streaming_recognize(requests=reqs()):
            # 한 응답 안에 확정된 앞부분 + 바뀔 수 있는 뒷부분이 따로 오므로 이어 붙인다
            rs = [r for r in resp.results if r.alternatives]
            if not rs:
                continue
            end = rs[-1].result_end_offset.total_seconds() if rs[-1].result_end_offset else None
            yield {"text": " ".join(r.alternatives[0].transcript.strip() for r in rs).strip(),
                   "final": all(r.is_final for r in rs), "audio_end": end}


def _short_phrases(hints: list[str], max_words: int = 3) -> list[str]:
    """긴 대사를 2~3어절씩 잘라 구문 힌트로."""
    out = []
    for h in hints:
        words = h.replace(",", " ").replace(".", " ").split()
        for i in range(0, len(words), max_words):
            p = " ".join(words[i:i + max_words]).strip(" !?…")
            if p and p not in out:
                out.append(p)
    return out[:20]
