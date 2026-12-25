// 엔진(로컬 서버) ↔ 화면 WebSocket 메시지 정의.
// 기준: 수행계획서 (5) 엔진과 화면 사이 인터페이스 표.
// 필드가 바뀌면 이 파일만 고치면 되도록, 화면 코드는 여기 있는 타입만 사용한다.

/** 대본 이탈 유형: 누락(건너뜀) · 반복 · 애드리브 */
export type DeviationType = 'skip' | 'repeat' | 'adlib'

/** 입력 구간: 대사 · 노래 */
export type Segment = 'dialogue' | 'song'

/**
 * 소리 원천: 녹음 파일 재생 · 마이크 · 대사 입력(테스트용, 입력한 글자를 인식 결과로 씀)
 * · 브라우저(화면이 마이크나 녹음 파일 소리를 16kHz 모노 PCM16 바이너리로 보냄. 서버를 인터넷에 올렸을 때)
 */
export type InputMode = 'file' | 'mic' | 'text' | 'browser'

// ── 화면 → 엔진 ──────────────────────────────────────────

/** 회차 시작 */
export interface SessionStart {
  type: 'session.start'
  show_id: string
  cue_file: string
  /**
   * (추가) 소리 원천. 실서버 · 모의 서버 모두 읽는다. 없으면 실서버는 .env 의 HELPER_INPUT 을 쓴다.
   * 모의 서버는 읽는다.
   */
  input?: InputMode
  /**
   * (추가) 큐 파일 내용 (CSV 또는 오롯플래닛 자막 JSON). 있으면 실서버는 서버 폴더에서 찾지 않고 이것을 읽는다 (인터넷 서버에서 내 대본으로 시험).
   * 녹음 재생(file)은 큐 파일 옆 녹음을 틀어야 해서 서버 폴더에서 찾는다.
   */
  cue_csv?: string
  /**
   * (추가) 연결이 끊겼다 다시 붙은 화면이 같은 회차를 이어서 연다. 배포본(Cloud Run --timeout 3600)은 WebSocket 을
   * 1시간에 끊고, 끊기면 서버가 회차를 닫는다. 서버는 resume_cue_id(마지막 위치)에서 추적을 다시 시작하고 관객 화면은 그대로 둔다.
   * 녹음 재생(file)은 녹음이 처음부터 다시 돌아서 이어서 못 연다 (engine.error)
   */
  resume?: boolean
  resume_cue_id?: number | null
  /**
   * (추가) 이 화면을 가리키는 무작위 값. 페이지를 열 때마다 새로 만들고 메모리에만 둔다 (탭을 복제해도 같은 값이 되지 않게).
   * 와이파이가 순간 끊기면 화면은 새 연결로 다시 붙는데 엔진은 예전 연결이 끊긴 줄 30초쯤 모른다. 엔진은 같은 client_id 의
   * 회차가 다른 연결에 살아 있으면 그 회차를 넘겨받고 예전 연결을 4409 로 닫는다 (안 그러면 동시 회차 제한에 자기 자신이 걸림).
   * 회차 시간 제한의 마감도 이 값으로 기억해서, 이어 열어도 처음 시작부터 센다. 없으면 엔진은 예전처럼 동작한다
   */
  client_id?: string
}

/**
 * (추가) 송출에 붙이는 것. link.ping 을 보내는 엔진에만 붙인다 (12/23 이전 엔진에 보내는 메시지는 전과 같음)
 * n = 화면이 매긴 번호. 엔진이 관객에게 내보낸 뒤 같은 번호로 send.ack 를 보낸다
 * seen = 마지막으로 받은 link.ping 의 t 그대로. 엔진은 이것으로 늦게 닿은 송출을 가려 버린다 (화면 컴퓨터의 시계는 쓰지 않음)
 */
export interface Numbered {
  n?: number
  seen?: number
}

/** 회차 종료 */
export interface SessionEnd extends Numbered {
  type: 'session.end'
  show_id: string
  /** (추가) 어느 화면의 회차인지. 끊긴 동안 누른 종료를 다시 붙은 뒤 새 연결로 보내도 엔진이 그 회차를 끝낼 수 있게 */
  client_id?: string
}

/** 설정 변경 */
export interface SettingsUpdate {
  type: 'settings.update'
  /** 이 일치 점수(0~1) 미만이면 알림을 띄우지 않음 */
  alert_threshold: number
}

/**
 * (추가) 테스트용 대사 입력. input 이 'text' 인 회차에서, 입력한 글자를 음성인식 결과 한 번으로 보고 추적한다.
 * 실서버는 실제 추적기 · 이탈 감지로, 모의 서버는 간단한 글자 유사도로 처리한다.
 */
export interface TestSay {
  type: 'test.say'
  text: string
}

/** 임시 자막의 출처: 인식된 말을 고친 것 · 오퍼레이터가 직접 쓴 것 */
export type SubtitleSource = 'recognized' | 'manual'

/**
 * (추가) 애드리브 임시 자막 송출. 대본에 없는 말을 오퍼레이터가 확인·수정해서 내보낸다.
 * 수행계획서에서는 '애드리브 임시 자막'이 이번 학기 범위 밖(Won't)이고 보조 화면에 송출 기능이 없었으므로(R3),
 * 팀 합의가 필요하다. 실서버는 받아서 회차 기록 · 로그에만 남긴다 (실제 송출은 2단계 송출 프로그램 연동).
 */
export interface SubtitleSend extends Numbered {
  type: 'subtitle.send'
  text: string
  source: SubtitleSource
}

/**
 * (추가) 위치 맞추기. 오퍼레이터가 대본 줄을 누르거나 이전/다음 버튼으로 추정 위치를 고친다.
 * 송출이 아니라 엔진의 추적 위치만 옮긴다. 엔진은 그 큐에서 추적 · 이탈 판단을 다시 시작한다.
 */
export interface PositionSet {
  type: 'position.set'
  cue_id: number
}

/**
 * (추가) 대본 큐 송출. 기본은 엔진이 추천한 큐를 오퍼레이터가 확인하고 직접 내보낸다 (마지막 판단은 사람).
 * auto = 화면의 '자막 넘기기 자동'이 보낸 것 (엔진은 회차 기록에 같이 남긴다).
 * 오롯플래닛 관객 화면은 신호 하나에 한 줄만 띄워서 한 번에 한 줄씩 보낸다. 실서버는 index 신호(암전 줄은 blackout)로
 * 바꿔 송출 채널로 보낸다 (engine/output.py).
 */
export interface CueSend extends Numbered {
  type: 'cue.send'
  cue_id: number
  auto?: boolean
}

/** (추가) 관객 화면 비우기. 잘못 보낸 줄을 바로 내리거나 비상일 때. 실서버는 blackout(화면 끄기) 신호로 보낸다. */
export interface ScreenClear extends Numbered {
  type: 'screen.clear'
}

/** (추가) 오퍼레이터가 이탈 알림을 잘못된 알림으로 닫음. since = 그 알림의 since. 엔진은 이탈 판단을 다시 시작하고 회차 기록에 남긴다 */
export interface DeviationDismiss {
  type: 'deviation.dismiss'
  since: number
}

/**
 * (추가) 엔진 → 관객 휴대폰 자막 화면 (/audience, 보기 전용). 오퍼레이터가 송출할 때마다 한 번, 붙자마자 지금 상태를 한 번.
 * 그 밖에 연결이 살아 있다는 link.ping 이 5초마다 온다 (t 없음, src/audience/useAudience.ts).
 * 화면은 보내는 메시지가 없고, 연 때마다 만든 무작위 번호만 주소에 붙인다 (?phone=). 다시 붙으면 엔진이 예전 연결의 자리를 넘겨준다.
 * kind: none(회차 시작, 자막 전) / line(자막 한 줄) / blank(화면 끔: 암전 줄, 관객 화면 비우기) / end(회차 끝)
 * tone: line(대사 · 가사 · 안내 · 임시 자막, 흰색) / desc(음향 같은 상황 설명, 주황색)
 */
export interface AudienceSubtitle {
  type: 'audience.subtitle'
  show_id: string | null
  kind: 'none' | 'line' | 'blank' | 'end'
  text: string
  tone: 'line' | 'desc'
  /** 엔진이 보낸 시각 (epoch ms) */
  at: number
}

/**
 * (추가) 음성인식 멈춤 / 다시 듣기. 음성인식은 쓸수록 요금이 나와서, 오퍼레이터가 필요 없는 구간(노래 가사를 몇 줄 한 번에 보낸 뒤,
 * 쉬는 시간 등)에 멈춘다 (12/3 사회혁신가 피드백).
 * 브라우저 소리 회차는 화면이 소리 보내기를 멈추므로 엔진은 따로 할 일이 없다. 서버 마이크 · 녹음 회차는 엔진이 받아서
 * 음성인식 요청을 멈춰야 한다 (엔진 담당 확인 필요).
 */
export interface ListenSet {
  type: 'listen.set'
  on: boolean
}

/**
 * (추가) 연결이 열리면 화면이 한 번 보낸다. 이것을 아는 엔진은 link.ping 을 1초마다 보낸다. 모르는 엔진(12/23 이전 배포)은
 * 무시하므로 아무것도 안 오고, 화면은 예전 방식으로 동작한다. 예전 화면 · 평가 도구는 안 보내므로 엔진도 더 보내는 것이 없다
 */
export interface LinkHello {
  type: 'link.hello'
  /** (추가) session.start 의 client_id 와 같은 값. 시간 제한으로 멈춘 회차는 다시 붙어도 session.start 를 보내지 않으므로, 엔진이 이것으로
   *  그 화면을 알아보고 손으로 보내는 자막을 계속 받는다. 모르는 예전 엔진은 무시한다 */
  client_id?: string
}

export type ClientMessage =
  | LinkHello
  | ListenSet
  | SessionStart
  | SessionEnd
  | SettingsUpdate
  | TestSay
  | SubtitleSend
  | PositionSet
  | CueSend
  | ScreenClear
  | DeviationDismiss

// ── 엔진 → 화면 ──────────────────────────────────────────

/** 인식 결과마다(1~2초) 추정 위치 갱신 */
export interface PositionUpdate {
  type: 'position.update'
  cue_id: number
  /** 신뢰도 0~1: 화면 줄을 믿을 만한 정도. 엔진은 마지막으로 위치를 확인한 점수를 보내고, 의심스러우면 0.5 ('불확실') */
  confidence: number
  /** 발화부터 이 메시지까지 걸린 시간 */
  latency_ms: number
  /**
   * (추가) 이번에 인식된 글자. 보조 화면 ⑤ 인식 글자(확인용)에 쓴다.
   * 수행계획서 화면 설계에는 있지만 메시지 표에는 없어서 엔진 담당과 확인 필요.
   */
  transcript?: string
  /**
   * (추가) 지나간 줄 함께 띄우기: 이번 이동으로 화면에 한 번도 안 뜨고 지나간 줄 중 엔진이 말한 것으로 본 줄 (있을 때만).
   * 빠른 주고받기에서 한 조각에 다음 줄까지 들어가면 바로 뒤 줄로 가서 그 사이 줄이 안 뜬다. 화면은 송출 칸에 참고로만 보여 준다
   * (관객 화면에는 보내지 않음).
   */
  passed_ids?: number[]
  /**
   * (추가) cue_id 가 한 줄 앞당긴 줄이면 true (whisper 에서 HELPER_ALIGN=lead_pace 를 켰을 때만, 없으면 실제로 들은 줄).
   * 배우가 곧 말할 것으로 보고 화면 줄만 먼저 옮긴 것이라 confidence 는 늘 0.5 이하다. 진짜 불확실한지는 heard_confidence 로 본다.
   */
  lead?: boolean
  /** (추가) lead 일 때만: 실제로 들은 줄 (cue_id 의 앞 줄). 자동 송출은 이 줄을 따라간다 */
  heard_id?: number
  /** (추가) lead 일 때만: heard_id 의 신뢰도 0~1. 뜻은 confidence 와 같다 */
  heard_confidence?: number
}

/** 이탈 판정 시. 대본으로 돌아오면 return_cue_id가 채워져 다시 온다. */
export interface DeviationAlert {
  type: 'deviation.alert'
  deviation_type: DeviationType
  /** 이탈 시작 시각 (epoch ms, 엔진 시계). 화면 컴퓨터의 시계와 다를 수 있어 어느 이탈인지 가리는 데만 쓴다 */
  since: number
  /** (추가) 이탈이 시작되고 이 알림을 보낼 때까지 지난 시간 (ms, 엔진 시계끼리 뺀 값). 없으면 since 를 시작 시각으로 본다 */
  elapsed_ms?: number
  /** 복귀한 큐. 아직 이탈 중이면 null */
  return_cue_id: number | null
  /** (추가) 약한 알림: 지금 대사를 말할 시간보다 한참 오래 말이 이어져서 애드리브로 의심만 함. 화면은 '확인 필요'로 보여 줌 */
  soft?: boolean
}

/** 입력 상태가 바뀔 때 */
export interface InputStatus {
  type: 'input.status'
  /** 음량 0~1. 0이면 입력 없음 */
  audio_level: number
  segment: Segment
  /**
   * (추가) 녹음 재생 회차에서 엔진이 재생 중인 위치(초). 화면이 같은 녹음(GET /session/audio)을
   * 이 위치에 맞춰 틀어, 소리를 들으면서 자막을 볼 수 있게 한다. 녹음 재생이 아니면 없음.
   */
  audio_sec?: number
}

/** (2단계, 연동 시) 송출 프로그램이 실제로 송출한 큐 */
export interface CueOnAir {
  type: 'cue.onair'
  cue_id: number
  /** 송출 시각 (epoch ms) */
  sent_at: number
}

/**
 * (추가) 엔진 오류. 회차를 못 열었거나(키 없음 · 큐/녹음 파일 없음 · 마이크 오류) 음성인식이 계속 실패할 때.
 * 화면 위에 띄워서 오퍼레이터가 원인을 바로 알게 한다.
 */
export interface EngineError {
  type: 'engine.error'
  message: string
  /**
   * session.start: 회차를 못 엶 / recognize: 음성인식이 연달아 실패하거나 끊김
   * / limit: 인터넷 서버의 1회 사용 시간이 다 되어 회차를 멈춤
   */
  during: 'session.start' | 'recognize' | 'limit'
  /**
   * (추가) 동시 회차 수가 차서 회차를 못 엶 (그럴 때만 true). 이어 열기(resume)가 이 오류로 거절되면 화면은 바로 끝내지 않고
   * 잠깐 다시 시도한다 (엔진이 예전 연결의 회차를 아직 닫지 않았을 수 있음)
   */
  busy?: boolean
}

/**
 * (추가) 연결이 살아 있다는 신호. link.hello 를 보낸 화면에 회차가 없을 때도 1초마다 온다. 와이파이에서 패킷만 사라지면 연결은
 * 열린 채 아무것도 안 오므로, 화면은 이것이 끊긴 것으로 멈춤을 알아챈다. t = 엔진이 켜진 뒤 흐른 시간(ms). 시각이 아니다
 */
export interface LinkPing {
  type: 'link.ping'
  t: number
}

/**
 * (추가) 송출 답. sent = 관객에게 내보냈는지. 아니면 why: late(늦게 닿아 버림), no-session(이 화면이 연 회차가 없음),
 * no-cue(모르는 큐), empty(빈 글자), channel(송출 프로그램에 신호를 못 보냄. 관객 휴대폰 화면에는 나갔을 수 있음)
 */
export interface SendAck {
  type: 'send.ack'
  n: number
  sent: boolean
  why?: 'late' | 'no-session' | 'no-cue' | 'empty' | 'channel'
}

export type ServerMessage = PositionUpdate | DeviationAlert | InputStatus | CueOnAir | EngineError | LinkPing | SendAck

const SERVER_TYPES = new Set<ServerMessage['type']>([
  'position.update',
  'deviation.alert',
  'input.status',
  'cue.onair',
  'engine.error',
  'link.ping',
  'send.ack',
])

/** 받은 문자열을 ServerMessage로 해석. 모르는 형식이면 null */
export function parseServerMessage(raw: string): ServerMessage | null {
  try {
    const msg = JSON.parse(raw)
    if (msg && typeof msg === 'object' && SERVER_TYPES.has(msg.type)) {
      return msg as ServerMessage
    }
  } catch {
    // JSON이 아니면 무시
  }
  return null
}
