# Src

Helper의 소스 코드를 두는 폴더입니다. 대본 위치 추적과 이탈 감지를 하는 엔진, 서버, 화면(시작 화면 · 오퍼레이터 팝업 · 팀 화면 · 관객 휴대폰 자막 화면)이 들어 있습니다.

## 구조

```
Src/
├── engine/          음성 처리와 대본 추적 (Python)
│   ├── cue_loader       ① 큐 시트 로더 (+ 정규화 · 자모 분해)
│   ├── numbers          ① 숫자를 한글 읽기로 (3시 → 세시, 대본과 인식 글자를 비교하기 전에)
│   ├── audio_input      ② 오디오 입력 (녹음 파일 재생 · 마이크 · 브라우저가 보낸 소리)
│   ├── vad              ② 음성 구간 감지 (Silero VAD, 소리 없는 조각은 음성인식에 안 보냄)
│   ├── stt/             ③ 음성인식 (faster-whisper / Google / CLOVA 스트리밍)
│   ├── aligner          ④ 대본 위치 추적
│   ├── deviation        ⑤ 대본 이탈 감지 (1차)
│   ├── protocol         엔진 → 화면 메시지 (ui/src/protocol.ts 와 같은 필드)
│   ├── output           ⑧ 송출 연동: 오퍼레이터 송출 → 오롯플래닛 관객 화면 신호
│   └── pipeline         ②~⑤ 연결 (재생 · 인식 · 상태 스레드)
├── server/          로컬 서버 (FastAPI, WebSocket ws://localhost:8000/ws). 인터넷에 올리는 방법은 DEPLOY.md, 인터넷 없이 노트북 한 대로는 OFFLINE.md
├── ui/              보조 화면 (React, Vite, TypeScript)
├── eval/            성능 측정 (정답 라벨로 ±1큐 정확도 · 도달 지연, suite.py 는 고정 시험 세트를 한 번에 돌려 표로)
├── tools/           convert_cues.py (큐 CSV → 화면 형식)
└── tests/           테스트 (pytest)
```

회차는 시작 화면(공연 이름 · 대본 파일)에서 열고, 엔진 설정은 `.env`에 적습니다 (설정 화면은 없음). ⑧ 송출 연동은 신호를 만드는 데까지 했고(`engine/output.py`), 실제 채널은 오롯플래닛과 전달 방식을 정한 뒤 붙입니다 (#46). ⑨ 자동 전진은 화면의 '자막 넘기기 자동'으로 들어 있고, 지금은 우리 관객 화면까지만 나갑니다 (오롯플래닛 송출 프로그램에는 이어져 있지 않음).

## 개발 환경

- Python 3.11 이상
- Node.js 22.18 이상 (`ui/`의 모의 서버를 `node mock/server.ts`로 바로 실행하기 때문)

## 엔진 · 서버 실행

```powershell
cd Src
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # 데이터 폴더 · 음성인식 엔진 · 키 경로를 채운다
uvicorn server.main:app --port 8000
```

- **처음 켤 때 whisper 모델(small, 약 460MB)을 받습니다.** 다 받을 때까지 8000번 포트가 안 열려서 화면에는 '엔진 연결 끊김'으로 보입니다. 인터넷 속도에 따라 몇 분 걸리고(12/23 확인 때 7분), 엔진 창에 '받는 중'이 나옵니다. 서버를 켜기 전에 `python -m engine.stt.whisper`로 미리 받아 둘 수 있습니다. 두 번째부터는 받지 않습니다. `HELPER_STT=google`이면 모델을 받지 않습니다
- PowerShell에서 `activate`나 `npm`이 "이 시스템에서 스크립트를 실행할 수 없으므로"라며 막히면, 그 창에서 `Set-ExecutionPolicy -Scope Process RemoteSigned`를 먼저 칩니다 (그 창에만 적용되고, 창을 새로 열면 다시 쳐야 함). 매번 치기 번거로우면 `-Scope CurrentUser`로 바꿔 한 번만 합니다.

`.env`에서 정하는 것:

| 항목 | 설명 |
|---|---|
| `HELPER_DATA_DIR` | 공연 데이터 폴더 (저장소 밖). 화면에서 고른 큐 파일 이름을 이 폴더에서 찾는다 |
| `HELPER_AUDIO_FILE` | 파일 재생 모드로 틀 녹음. 비우면 큐 파일과 같은 폴더의 첫 `.wav` (16kHz 모노) |
| `HELPER_INPUT` | `file`(녹음 파일 재생, 기본) / `mic`(마이크. 녹음 파일이 필요 없음) / `text`(대사 입력 테스트) / `browser`(화면이 보낸 소리). 화면에서 시작하면 늘 화면에서 고른 소리 입력을 쓰고(`session.start`의 `input`), 이 값은 그 칸이 없을 때만 씀 |
| `HELPER_MIC_DEVICE` | 마이크 장치 번호 또는 이름 일부. 비우면 기본 장치 (`python -m engine.audio_input --list`로 확인) |
| `HELPER_STT` | `whisper`(로컬, 기본) / `google`(chirp_3 3초 조각) / `google_stream`(long 실시간) / `clova_stream` |
| `HF_HOME` | whisper 모델(small 약 0.5GB)을 둘 폴더. 비우면 사용자 폴더의 `.cache/huggingface`. 미리 받기는 `python -m engine.stt.whisper` (안 받아 두면 엔진을 처음 켤 때 받음, 인터넷 없이 쓰는 준비는 [OFFLINE.md](OFFLINE.md)) |
| `HELPER_CHUNK_SEC` / `HELPER_HOP_SEC` | 음성인식에 보내는 조각 길이 / 간격. 비우면 음성인식 엔진의 권장값 (google 3초를 1.5초마다, whisper 3초를 안 겹치게). 배포본(Dockerfile)은 2.5초를 1초마다. 간격을 짧게 하면 조각이 겹쳐 반응이 빨라지지만 CPU · API 사용량이 늘어남 |
| `GOOGLE_STT_HEDGE` | 같은 인식 요청을 동시에 몇 번 보낼지 (기본 2). 먼저 온 답을 써서 인식이 느릴 때를 피함 (도달 지연 중앙 약 3.0 → 2.6초, 인식 비용 2배). `1`이면 비용 절반. 구글 US 인식 요청 한도는 프로젝트당 분당 201번이라, 3초 조각을 1.5초마다 2번씩이면 회차 하나가 분당 80번 (동시에 2회차까지), 2.5초를 1초마다면 분당 120번 (동시에 1회차, 배포본) |
| `GOOGLE_STT_QUOTA_COOLDOWN_SEC` | 구글 요청 한도(429)에 걸리면 이 시간(초, 기본 60) 동안 같은 요청을 1번만 보냄 (배포본 회차 하나 분당 120 → 60번). 실패한 조각은 다시 보내지 않고, 지나면 `GOOGLE_STT_HEDGE` 값으로 돌아감. `0`이면 끔 |
| `HELPER_SONG_HOP_SEC` | 노래 구간 간격 (기본 끔). 추적 위치가 가사 줄일 때만 이 간격으로 조각을 보내 인식 비용을 줄인다 (12/3 회의: 노래에는 애드리브가 없음). 저장한 chirp 기록으로 다시 계산하면 (`개발/results/song_hop_1207`) 2초일 때 요청 21~25% 감소, ±1큐는 1차 −1.4~−2.1점 · 받아쓰기 녹음 그대로, 노래 뒤 첫 대사가 뜨는 시간이 받아쓰기 녹음에서 2.0 → 3.0초. 3초는 1차 가사 정확도가 11점 떨어져서 권하지 않음. 노래 바로 뒤 애드리브 알림도 그만큼 늦을 수 있어 배포본은 끔. 12/3 회의의 '가사 묶음 첫 줄만 인식하고 멈췄다가 다시 켜기'도 같은 기록으로 재 봤지만(12/8, `개발/results/song_pause_1208`: 묶음 남은 줄을 부를 시간 x 0.5 ~ 0.9 동안 멈춤) 요청은 6 ~ 30%만 줄고 1차 가사 ±1큐가 91 ~ 69%로 떨어져서 넣지 않음. 묶음 송출(화면)과 이 간격 설정으로 대신함 |
| `HELPER_STT_WORKERS` | 조각 인식 요청을 동시에 몇 개까지 보낼지. 비우면 엔진 기본값 (whisper 1 · google 3). 인식 한 번이 간격보다 오래 걸려도 (chirp_3 요청당 1~2초, p95 2.2초) 밀리지 않게 겹쳐 보냄 |
| `HELPER_HINTS` | `1`이면 현재 큐 + 다음 3큐 + 지나간 2큐를 음성인식에 힌트로 줌 (1차 실험에서 정확도가 가장 크게 오른 방법. 지나간 줄은 배우가 되돌아가 말한 대사를 알아듣게, `HELPER_ALIGN=hint_back=0`이면 예전처럼 앞쪽만) |
| `HELPER_VAD` | `1`이면 조용하고 말소리도 없는 조각은 음성인식에 보내지 않음 (조각 방식 엔진만. API 비용 절약 · 무음에서 힌트를 지어내는 것 줄이기) |
| `HELPER_ALIGN` | 위치 추적기 설정 덮어쓰기 (보통은 비워 둠). 쉼표로 여러 개, 예: `ahead=10,lost_window=20`. 이름은 `engine/aligner.py`의 `Aligner` 참고, 틀린 이름이면 회차가 시작되지 않고 서버 로그에 "회차 시작 실패" |
| `HELPER_DETECT` | 이탈 감지 설정 덮어쓰기 (보통은 비워 둠). 쉼표로 여러 개, 참 · 거짓은 1 / 0. 예: `early_after_sec=0,slow_gap_sec=0` 이면 먼저 약한 알림을 끔 (12/2 전과 같음). 이름은 `engine/deviation.py`의 `DeviationDetector` 참고, 틀린 이름이면 회차가 시작되지 않음. 배포본에서 문제가 보일 때 다시 빌드하지 않고 설정만 바꾸는 용도 |
| `DEVIATE_AFTER_SEC` | 말소리가 이 시간 동안 대본과 안 맞으면 이탈 알림 (기본 2초. 11/30 대본 삭제 시험으로 3 → 2초, 잘못된 알림은 늘지 않고 알림이 약 1초 빨라짐) |
| `HELPER_INPUTS` / `HELPER_ACCESS_CODE` / `HELPER_MAX_SESSION_SEC` / `HELPER_MAX_SESSIONS` | 인터넷 서버용. 받을 소리 입력, 접속 코드, 회차 1번 최대 시간(초), 동시에 열 수 있는 회차 수. 비우면 제한 없음 ([DEPLOY.md](DEPLOY.md)) |
| `HELPER_OUTPUT` | 송출 신호 채널 (`engine/output.py`). 비우면 `log`: 서버 로그와 회차 기록(`signal`)에만 남김. `off`면 신호를 안 만듦. 실제 오롯플래닛 채널은 전달 방식이 정해지면 추가 |
| `HELPER_LOG_DIR` | 회차 기록 폴더. 비우면 `Src/logs`, `off`면 안 남김. 회차마다 `날짜_시각_공연ID.jsonl` 한 파일에 인식 글자 · 추적 위치 · 이탈 알림이 쌓인다 (형식은 `engine/session_log.py`). `eval/run_eval.py --results`에 그대로 넣어 다시 돌려 볼 수 있다 |

키(Google 서비스 계정 JSON, CLOVA Secret Key)와 공연 데이터는 저장소에 넣지 않습니다. `.env`, `keys/`, `*.wav`는 `.gitignore`에 들어 있습니다.

## 화면과 연결해서 보기

1. 엔진 서버를 켠다 (위). 모의 서버(`npm run mock`)는 끈다 — 같은 8000번 포트를 쓴다.
2. 큐 CSV가 화면 형식(`id, order, type, speaker, text`)이 아니면 바꾼다:
   `python tools/convert_cues.py <원본.csv> <HELPER_DATA_DIR 안의 새 파일.csv>`
3. `cd ui`, `npm run dev` (처음 한 번은 `npm install` 먼저) → http://localhost:5173 → 대본 파일에서 바꾼 큐 파일을 고른다
4. 접힌 **시험용 설정**을 펴서 소리 입력을 **음성 파일**로 바꾸고 **시작**을 누른다. 그대로 두면 기본값인 **내 마이크**(이 브라우저의 마이크)로 시작한다
5. 엔진이 녹음(`HELPER_AUDIO_FILE`, 비우면 큐 파일 옆의 `.wav`)을 실제 시간 속도로 재생하며 위치 · 이탈 알림을 보낸다

### 마이크로 실행

```powershell
python -m engine.audio_input --list      # 입력 장치 목록 (* = 기본 장치)
python -m engine.audio_input --test 3    # 3초 받아서 음량 표시 (소리는 저장하지 않음)
```

위 4번에서 소리 입력을 **마이크**로 고르면 엔진이 이 컴퓨터의 마이크를 직접 받는다 (기본 장치가 아니면 `.env`의 `HELPER_MIC_DEVICE`에 적고 서버를 켠다). 브라우저가 받는 **내 마이크**와 다르다. 녹음 파일 없이 마이크 소리로 추적하고, **회차 종료**까지 계속된다. 마이크는 16kHz 모노로 열고, 장치가 거절하면 장치 기본 주파수로 열어 16kHz로 바꾼다. 최근 60초만 메모리에 두고 저장하지 않는다.

`HELPER_VAD=1`은 Silero VAD(faster-whisper에 들어 있는 ONNX 모델, torch 없이)로 조용하고 말소리도 없는 조각만 건너뛴다. 1차 데이터에서 Silero 기본 설정(문턱 0.5)으로 거르면 음악 위 대사 · 노래를 놓쳐 chirp ±1큐 정확도가 83% → 55%(가사 88% → 38%)로 떨어져서, 문턱을 0.1로 낮추고 −40dBFS보다 큰 조각은 그대로 보낸다 (정확도 그대로, 건너뜀 1~2%: 공연 시작 전 무음).

whisper 안에도 같은 Silero VAD가 있다(`WHISPER_VAD`). 기본 설정으로 켜 두면 1차 원본 조각의 60%를 빈 결과로 버려서(±1큐 38.5%) 12/1부터 끈다. 끄면 노래에서 같은 구절을 되풀이해 적는 환각이 남아 반복 억제(`WHISPER_REP_PENALTY=1.3`, `WHISPER_NO_REPEAT=3`)를 같이 쓴다. whisper small, 3초를 3초마다 기준 1차 38.5 → 65.1%, 2차(공식 대본, 영상 앞 5.9분) 70.9 → 79.9% (`개발/results/whisper_1201`, `개발/results/orot_1201`).

## 화면(protocol.ts)과 맞춘 방식 · 팀에서 정할 것

| 항목 | 지금 엔진이 하는 방식 (임시) | 정할 것 |
|---|---|---|
| 큐 CSV 열 | 화면 형식과 1차 데이터 형식(`cue_id, act, scene, type, speaker, text_ko`) 둘 다 읽음 | 열 이름 하나로 통일 |
| 오롯플래닛 자막 파일 (#46) | 내용이 `{`로 시작하면 자막 파일(JSON)로 읽음. `idx`를 큐 번호로(송출 신호 `index`의 `subtitle_idx`와 같은 번호), `kor` 문장을 추적 대사로, 순서는 파일 순서. `kor` 문장이 빈 줄은 안내로 두어 추적하지 않음. 파일에 유형과 화자가 없어 대사로 보고, 우리가 줄에 `type`, `speaker` 칸을 더하면 그 값을 씀 (가사 줄에 `type`을 적어야 노래 구간에서 이탈 알림을 끔. `engine/cue_loader.py` `parse_subtitle_json`). 자막 서식 (12/3 회의): 괄호 안 인물 이름(휴대폰 파란색), 꺾쇠 안 글자(주황색)는 배우가 말하지 않아 위치 추적, 말하는 시간, 음성인식 힌트에서 뺌 (`spoken_text`. 화면과 관객에게는 그대로). 빼고 나면 말할 글자가 없는 대사, 가사 줄(`<음악: 제목>` 같은 줄)은 안내로 두어 추적하지 않음. CSV도 같음 | 실제 자막 파일로 괄호, 꺾쇠 쓰임 확인 |
| 큐 파일 전달 | 화면이 큐 파일 내용(`cue_csv`, CSV 또는 자막 JSON)을 함께 보내면 그것을 읽음. 없거나 녹음 재생 회차면 파일 **이름**을 `HELPER_DATA_DIR`에서 찾음 (녹음 재생은 큐 파일 옆 녹음을 틀어야 해서) | — |
| 이탈 유형 | 대본에 없는 말이 `DEVIATE_AFTER_SEC` 이어지면 시작 알림을 `adlib`으로 보내고, 복귀 알림에 진짜 유형(skip/repeat/adlib). 누락(안 들린 대사 2\~6줄을 건너뜀. 다음에 맞은 위치로 한 번 확인하고, 앞줄로 돌아오면 취소) · 반복(들었던 앞 대사로 되돌아감. 추적기가 2큐 넘게 앞으로 갔다가 6초 안에 원래 줄 중간이나 그 사이 줄로 돌아온 것은 추적기가 바로잡은 것으로 보고 알림 안 함)은 기다리지 않고 복귀 큐를 채운 알림 하나로 보냄. 감지 상태(정상 · 의심 · 재탐색 · 이탈 · 노래 · 입력 없음)는 엔진 로그에만 남김 진짜 목소리 애드리브용 (11/30): 안 맞는 말 두 번 뒤 빈 인식(음악, 쉼)이 끼어도 이어서 셈, 지금 줄과 70점 넘게 비슷할 때만 '인식이 조금 틀린 대사'로 봄(예전 55점), 지금 대사를 말할 시간(초당 4음절)보다 4초 넘게 말이 이어지면 약한 알림(`soft`, 화면은 '확인 필요'). 노래 구간(추적기가 가사 줄)에서도 가사와 안 비슷한 말이 4초 넘게 이어지면 약한 알림 (노래 바로 뒤 애드리브용, `song_after_sec`). 먼저 약한 알림 (12/2): 이탈 알림 기준보다 먼저 안 맞는 말이 두 번 · 0.8초 이어지면(`early_after_sec`) 약한 알림을 보내고, 이어지면 같은 since 로 이탈 알림, 그 전에 돌아오면 약한 복귀 알림. 결과가 3초마다인 whisper 는 안 맞는 결과 한 번에 (`slow_gap_sec`). 5초 동안 안 이어지면 약한 복귀로 닫음(`early_ttl_sec`). 위치 맞추기 · 알림 닫기도 먼저 보낸 약한 알림을 다룸. 12/3: 결과가 1초마다여도 안 맞는 결과 한 번의 글자 중 대본으로 설명 안 되는 부분이 14자모 이상이면 바로 약한 알림(`extra_jamo`, 끄려면 `HELPER_DETECT=extra_jamo=0`), 노래 구간에서 가사와 안 비슷한 긴 말(18자모 이상)이 두 번 이어지면 4초를 안 기다림(`song_long_jamo`). 힌트까지 지운 실시간 46건에서 찾음 29 → 34, 첫 알림까지 중앙 4.1 → 3.6초, 정답 밖 알림 그대로. 강한 알림은 예전과 같음 | 화면에 '미정' 유형 추가 (`engine/deviation.py`의 `START_TYPE`만 바꾸면 됨), 감지 상태를 화면에 보낼지 |
| 노래 구간 | 현재 위치 큐가 가사면 `segment: "song"`, 노래 구간에서는 이탈 알림을 보내지 않음 | 오퍼레이터가 노래 구간을 지정하는 메시지 |
| 상태 메시지 | `input.status`를 1초마다 보냄 (화면은 5초간 메시지가 없으면 '엔진 응답 없음') | — |
| 신뢰도 | 화면 줄을 믿을 만한 정도(0~1)를 보냄. 마지막으로 위치를 확인한 점수이고, 약하게 맞아서 옮겼거나 지금 줄이 힌트를 베낀 것으로 의심되거나 큰 이동 후보가 기다리는 중이면 0.5 (화면 '불확실') | — |
| 위치 맞추기 | `position.set {cue_id}`를 받으면 추적 위치를 그 큐로 옮기고(추적 대상이 아니면 그 앞 추적 큐) 이탈 판단도 거기서 다시 시작. 이탈 중이었으면 그 큐를 복귀로 알림. 신뢰도 1.0 위치 갱신을 보냄 | 공연 중 잘못 눌렀을 때 되돌리기 |
| 녹음 같이 듣기 | 녹음 재생 회차면 `GET /session/audio`로 녹음 파일을 주고, `input.status`에 엔진 재생 위치 `audio_sec`(초)을 담음 | — |
| 오류 알림 | 회차를 못 열면(키 없음 · 큐/녹음 파일 없음 · 마이크 오류) `engine.error {message, during: "session.start"}`, 음성인식이 3번 연달아 실패하거나 스트리밍이 끊기면 `during: "recognize"`, 인터넷 서버의 1회 사용 시간이 다 되면 `during: "limit"`로 화면에 알림 (서버 로그에도 남김) | — |
| 소리 입력 선택 | `session.start`의 `input`(file / mic / text / browser)을 읽음. 없으면 `.env`의 `HELPER_INPUT` | — |
| 브라우저 소리 | `input: "browser"` 회차에서 화면이 보내는 바이너리 메시지를 16kHz 모노 PCM16 소리로 받아 마이크처럼 추적함. 화면은 테스터의 마이크나 고른 녹음 파일을 0.1초 조각으로 보냄 (`ui/src/browserAudio.ts`). 서버는 소리를 저장하지 않음 | — |
| 대본 큐 송출 | `cue.send {cue_id, auto}`를 받아 오롯플래닛 신호 `index {subtitle_idx: cue_id}`로 바꿔 `HELPER_OUTPUT` 채널로 보냄. 유형이 암전인 큐는 `blackout`(화면 끄기). `auto`는 화면의 자막 넘기기 자동이 보낸 것으로 회차 기록에 같이 남김. `screen.clear`(관객 화면 비우기)도 `blackout`. `deviation.dismiss {since}`(오퍼레이터가 잘못된 이탈 알림을 닫음)는 이탈 판단을 다시 시작하고 회차 기록에 `dismiss`로 남김. 관객 화면은 신호 하나에 한 줄만 띄워서 송출 한 번에 한 줄. 노래 가사만 화면이 3 ~ 4줄 묶음의 첫 줄 번호를 보내고, 관객 휴대폰 화면에는 묶음 전체를 띄움 (`server/audience.py` `song_block`) | 실제 채널(전달 방식, 인증) (#46) |
| 관객 휴대폰 자막 화면 | 휴대폰으로 보조 화면 주소에 `?view=audience`를 붙여 열면 송출한 자막만 크게 보임. 엔진이 `/audience` 웹소켓으로 송출한 줄 글자(대사는 `[화자]`, 가사는 `♪`, 음향은 주황)를 바로 보내고, 늦게 들어온 휴대폰에는 지금 줄을 보냄. 접속 코드 없이 보기만 함. 동시에 `HELPER_AUDIENCE_MAX`(기본 200)대까지, 0이면 끔 (`server/audience.py`) | 오롯플래닛 관객 화면을 쓰면 필요 없음. 시연과 오롯플래닛 연동 전 시험용 |
| 대사 입력 테스트 | `input: "text"` 회차에서 `test.say {text}`를 음성인식 결과 한 번으로 보고 실제 추적기 · 이탈 감지로 따라감 (음성인식 엔진 · 키 · 녹음 불필요). 같은 대사를 다시 쳐서 반복도 시험할 수 있게 걸러내기는 하지 않음. 애드리브 알림은 대본에 없는 말을 두 번, `DEVIATE_AFTER_SEC` 넘게 걸쳐 쳐야 뜸 | — |
| 애드리브 임시 자막 | `subtitle.send {text, source}`를 받아 오롯플래닛 신호 `emergence {rendered_text: text}`(긴급 문구)로 보냄. 대본에 없는 글자를 띄울 신호가 이것뿐. 회차 기록(`subtitle`)에도 남김 | — |

## 성능 측정 (eval)

정답 라벨(Audacity 라벨 내보내기: `시작초<TAB>끝초<TAB>큐번호`)로 위치 추적 성능을 잰다. 큐 시트 · 라벨 · 녹음은 저장소 밖 경로로 준다.

```powershell
cd Src
# 실제 음성인식으로 처음부터 (대본 힌트가 추적 위치를 따라 바뀜, 실시간으로 기다리지 않음)
python -m eval.run_eval --cues <큐.csv> --labels <라벨.txt> --audio <녹음.wav> --engine whisper --chunk 3 --save <인식결과.jsonl>
# 실시간: 실제 Pipeline 을 녹음 길이만큼 돌려 화면에 보인 그대로 (처리 시간 · 동시 요청 · 건너뛴 조각까지 반영)
python -m eval.run_eval --cues <큐.csv> --labels <라벨.txt> --audio <녹음.wav> --engine google --hop 1.5 --realtime --workers 3 --save <기록.jsonl>
# 저장해 둔 인식 결과로 추적기만 다시 (몇 초)
python -m eval.run_eval --cues <큐.csv> --labels <라벨.txt> --results <인식결과.jsonl>
# 개선 전 추적기와 비교 / 설정 바꿔 보기
python -m eval.run_eval ... --baseline
python -m eval.run_eval ... --set accept=60 --set small_step=5
# 도달 지연을 '조각 대기 + 인식 + 나머지' 로 나눠 보기 (--realtime --save 기록, 옆에 .summary.json 이 있어야 함)
python -m eval.latency --cues <큐.csv> --labels <라벨.txt> --run <기록.jsonl>
```

| 지표 | 뜻 |
|---|---|
| ±1큐 정확도 | 0.5초마다 화면 큐와 정답 큐를 비교, 1칸 이내면 정답 (대사 · 가사 따로도 냄) |
| 도달 지연 | 배우가 큐를 시작한 뒤 화면이 그 큐를 처음 보여 주기까지 (중앙값 · 90%) |
| 못감 | 끝까지 화면에 안 나온 큐 수 |
| 뒤로 · 큰점프 | 화면이 뒤로 가거나 3큐 이상 건너뛴 횟수 |

### 이탈 감지 (eval/deviation_eval.py)

이탈(누락 · 반복 · 애드리브)을 넣은 시험 녹음의 인식 결과를 위치 추적기 + 이탈 감지기에 다시 넣어 본다. 정답 JSON에는 이탈마다 유형 · 시작 시각 · 배우가 대본으로 돌아온 시각 · 복귀 큐를 적는다. 정답을 안 주면 이탈이 없는 녹음으로 보고, 나온 알림을 모두 잘못된 알림으로 센다.

```powershell
python -m eval.deviation_eval --cues <큐.csv> --run <이탈 녹음 인식결과.jsonl> <정답.json> --run <원본 인식결과.jsonl>
python -m eval.deviation_eval ... --baseline                         # 1차 감지기 설정
python -m eval.deviation_eval ... --set deviate_after_sec=3 --aset heard_score=55   # 감지기 / 추적기 설정
```

| 지표 | 뜻 |
|---|---|
| 찾음 · 유형 맞음 | 이탈 시작 \~ 복귀 + 10초 안에 알림이 나옴 / 마지막 알림의 유형이 정답과 같음 |
| 감지 지연 | 이탈 시작 → 첫 알림 (시계는 조각 끝 + 인식에 걸린 시간) |
| 복귀 표시 시간 | 배우가 대본으로 돌아온 시각 → 복귀 알림 (복귀 큐가 정답 ±1큐면 '복귀 큐 맞음') |
| 잘못된 알림 / 10분 | 정답 구간 밖 알림 (같은 since의 시작 · 복귀 알림은 한 건) |

### 대본 삭제 시험 (eval/script_deletion.py)

진짜 녹음 · 진짜 목소리로 애드리브 감지를 잰다. 녹음은 그대로 두고 큐 목록에서 대사를 지우면, 배우가 그 줄을 말하는 동안이 대본에 없는 말이 된다. 지울 대사를 서로 떨어지게 여러 벌로 나눠 지우고 저장된 인식 기록으로 다시 돌려, 대사 장면 / 노래 옆으로 나눠 찾는 비율과 잘못된 알림(강한 / 약한)을 낸다. 인식 기록은 지운 줄이 대본 힌트에 있던 것이라 실제보다 조금 유리해서 설정 비교에 쓰고, 최종 값은 지운 큐 파일로 실시간 측정해 확인한다. 예전 이탈 녹음(원본을 자르고 합성 음성 애드리브를 넣은 것)은 실제 목소리와 달라 11/30부터 쓰지 않는다.

```bash
python -m eval.script_deletion --cues <큐.csv> --labels <라벨.txt> --run <원래 대본으로 잰 인식결과.jsonl>
python -m eval.script_deletion ... --set near_score=55 --set keep_on_quiet=0 --set overrun_rate=0   # 11/30 전 감지기
python -m eval.script_deletion ... --lines 2 --aset copy_skip=0 --json out.json   # 이어진 대사 2줄 지움, 추적기 설정, 결과 파일
python -m eval.script_deletion --truth <지운_truth.json> --run <실시간 결과.jsonl> --full-cues <원래 큐.csv> [--truth ... --run ...]   # 실시간 지움 기록 채점
```

찾음은 알림 아무거나 / 강한 알림(soft 아님)으로 나눠 세고, 끝나기 전 찾음(첫 알림이 배우가 대본으로 돌아오기 전), since 오차(감지기가 잡은 시작 - 정답 시작), 복귀 지연, 지운 줄이 인식 글자로 적힌 비율(글자로 잡을 수 있는 상한), '인식된 말' 칸에 담긴 비율도 낸다. 실시간 채점은 정답 시작 때 추적 위치가 노래 줄 위였는지 대사 줄 위였는지로 나눈다.

누락은 반대로 대본에 줄을 끼워 넣어 잰다 (`eval/script_insertion.py`). 이어지는 두 대사 A, B 사이에 다른 공연 대본의 대사를 끼우면, 배우가 그 줄을 말하지 않고 B로 간 것이 된다. 끼우는 줄은 7음절쯤 넘는 대사만 쓴다 (짧은 줄은 인식이 빈 사이에 말했을 수도 있어서 추적기가 누락 근거로 세지 않음).

```bash
python -m eval.script_insertion --cues <큐.csv> --labels <라벨.txt> --run <인식결과.jsonl> --pool <다른 공연 큐.csv> --lines 2
```

반복은 녹음 기록을 되풀이해 잰다 (`eval/record_repeat.py`). 배우가 대사 A를 말한 구간의 인식 기록을 다음 줄 B 시작 자리에 한 번 더 넣고 뒤 기록을 그만큼 미루면, B로 가기 전에 A로 돌아가 다시 말한 것이 된다. 노래는 후렴처럼 같은 줄을 되풀이하는 일이 흔해서 노래 구간 반복은 일부러 알리지 않는다 (노래 옆 숫자는 낮은 게 맞음).

```bash
python -m eval.record_repeat --cues <큐.csv> --labels <라벨.txt> --run <인식결과.jsonl> --lines 1
```

### 공연장 소리 조건 모의 (eval/hall_sim.py, #49)

공연장에서는 노트북 마이크로 스피커 소리를 받게 될 가능성이 높다 (12/3 회의). 스피커로 틀고 다시 받는 실제 거리 시험 전에, 녹음에 울림(소리가 벽 · 천장에 부딪혀 남아 울리는 것) · 거리 · 객석 소리를 섞어 얼마나 버티는지 본다. 스피커에서 멀수록 바로 오는 소리는 작아지고 울림이 커져 발음이 뭉개진다. 가짜 방 응답(RT60 1.0초, 1m 에서 직접음이 울림보다 4dB 큼)과 합성 박수라 실제와 다를 수 있다.

```bash
python -m eval.hall_sim --audio <녹음.wav> --out <결과.wav> --dist 3                         # 울림 + 3m
python -m eval.hall_sim --audio <녹음.wav> --out <결과.wav> --crowd --babble <다른 녹음.wav> --cues <큐.csv> --labels <라벨.txt>   # 객석 웅성임 + 노래 끝 · 40초마다 박수
```

12/8 측정 (2차 녹음, chirp_3 배포 설정 실시간, 녹음마다 1번, main cc1b104 로 채점. 기록은 저장소 밖 `개발/results/hall_sim_1208`). 1차는 원래 공연장에서 녹음된 소리라 울림을 한 번 더 씌우게 되어 뺌

| 조건 | ±1큐 | 도달 중앙 | 도달 p90 | 빈 인식 결과 | 잘못된 알림 |
|---|---|---|---|---|---|
| 원래 녹음 | 95.6% | 2.0초 | 3.1초 | 9% | 0 |
| 객석 웅성임 + 박수 | 92.2% | 2.1초 | 3.6초 | 8% | 0 |
| 울림 + 3m | 83.4% | 2.4초 | 5.1초 | 13% | 2 (약한 2) |
| 울림 + 5m | 72.7% | 2.4초 | 4.1초 | 16% | 1 |
| 울림 3m + 객석 | 66.9% | 3.2초 | 13.5초 | 19% | 2 (약한 1) |

- 객석 소리만으로는 거의 그대로 (92%). 크게 떨어지는 것은 울림과 거리 (3m 83%, 5m 73%)
- 울림 · 웅성임까지 글자로 적어서(적은 글자가 원래의 1.7 ~ 2.3배) 틀린 줄로 가는 일이 늘어남
- 울림이 크면 chirp 가 소리 대신 힌트로 준 대본 줄을 그대로 베끼는 결과가 늘어남 (조각의 14 ~ 20%, 깨끗한 녹음 3 ~ 6%). 너무 빠름으로 걸러져 화면이 멈춤. 베낀 조각만 힌트 없이 다시 인식해 봤지만(12/8, 울림 3m) 35번 중 31번이 빈 결과라 효과가 없어 넣지 않음
- 가짜 방 응답과 합성 박수라 실제 공연장과 다를 수 있음
- 공연장에서는 노트북을 스피커(또는 무대 모니터 스피커) 1m 안에 두거나, 허락되면 음향 콘솔 출력을 받는 것이 좋음. 스피커를 받으면 1m · 3m · 5m 실제 거리 시험으로 확인할 것

## 테스트

```powershell
cd Src
python -m pytest
```

저장소에 있는 샘플 대본(`ui/mock/sample_cues.csv`)과 가짜 음성인식만 써서, 소리 · 키 · 공연 데이터 없이 돈다. `tests/test_protocol.py`는 엔진 메시지 필드가 `ui/src/protocol.ts`와 같은지 확인하므로, 화면 규약이 바뀌면 여기서 먼저 깨진다.

### 자동 테스트 (GitHub Actions)

PR을 올리거나 main에 합쳐지면 `.github/workflows/test.yml`이 자동으로 돈다. 결과는 PR 화면의 체크(✅ / ❌)와 저장소 **Actions** 탭에서 본다.

| 검사 | 하는 일 |
|---|---|
| 엔진 (pytest) | Python 3.11에 `requirements-test.txt`만 설치하고 `python -m pytest` |
| 화면 (lint · build) | Node 22에서 `npm ci` → `npm run lint` → `npm run build` |

`requirements-test.txt`는 테스트에 필요한 가벼운 패키지만 담는다 (음성인식 라이브러리 제외). 새 테스트가 다른 패키지를 쓰면 여기에도 추가한다.

## 올리지 않는 파일

- 공연 대본, 자막 큐 파일, 공연 음원: 제작사 자산이라 저장소에 올리지 않습니다. 테스트에는 직접 만든 예시 큐 파일을 씁니다.
- 음성인식 모델 파일, API 키, 가상환경 폴더
- 회차 기록(`Src/logs/`): 대본과 인식 글자가 들어 있음
