import { useCallback, useEffect, useReducer, useRef } from 'react'
import type { Delivery } from './delivery'
import {
  parseServerMessage,
  type ClientMessage,
  type CueSend,
  type CueOnAir,
  type DeviationAlert,
  type DeviationType,
  type EngineError,
  type InputStatus,
  type LinkPing,
  type PositionUpdate,
  type ScreenClear,
  type SessionEnd,
  type SendAck,
  type ServerMessage,
  type SubtitleSend,
} from './protocol'
import { DEFAULT_ALERT_THRESHOLD } from './settings'

/** 엔진 주소. 실서버와 모의 서버 모두 기본값을 쓴다. .env.local의 VITE_ENGINE_URL로 바꿀 수 있다. */
export const ENGINE_URL: string = import.meta.env.VITE_ENGINE_URL ?? 'ws://localhost:8000/ws'

/** 관객 휴대폰 자막 화면이 붙는 주소 (엔진의 /ws 옆 /audience, 접속 코드 없음) */
export const AUDIENCE_URL: string = ENGINE_URL.replace(/\/ws(?=$|[?#])/, '/audience')

/** 인터넷 서버가 접속 코드를 받는지 (VITE_NEED_CODE=1 로 빌드) */
export const NEED_CODE: boolean = import.meta.env.VITE_NEED_CODE === '1'

/** 접속 코드를 붙인 엔진 주소 */
export function engineUrl(code: string): string {
  if (!code) return ENGINE_URL
  return `${ENGINE_URL}${ENGINE_URL.includes('?') ? '&' : '?'}code=${encodeURIComponent(code)}`
}

/**
 * denied: 서버가 접속 코드가 틀렸다고 연결을 닫음 (다시 연결하지 않음)
 * taken: 같은 client_id 의 다른 연결이 이 회차를 넘겨받아 서버가 이 연결을 닫음 (다시 연결하지 않음)
 * rejoining: 연결은 열렸는데 이어 열기가 '동시 회차'로 거절돼 다시 시도하는 중. 회차가 없으므로 화면은 끊긴 것처럼 다룬다
 */
export type Connection = 'connecting' | 'open' | 'closed' | 'denied' | 'taken' | 'rejoining'

/** 서버가 접속 코드가 틀렸을 때 닫는 코드 (server/main.py) */
const CLOSE_DENIED = 4401
/** 같은 화면의 새 연결이 회차를 넘겨받아 서버가 예전 연결을 닫는 코드 (server/main.py 의 CLOSE_TAKEN) */
const CLOSE_TAKEN = 4409

export function newClientId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  // http 로 연 화면(같은 와이파이의 다른 기기에서 노트북 엔진에 붙을 때)에는 randomUUID 가 없다
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
}

/**
 * 이 화면을 가리키는 무작위 값 (session.start 의 client_id). 페이지를 열 때마다 새로 만들고 메모리에만 둔다
 * (sessionStorage 에 두면 탭을 복제할 때 같은 값이 되어 두 창이 서로 회차를 넘겨받는다)
 */
export const CLIENT_ID: string = newClientId()

/** 이어 열기가 '동시 회차'로 거절되면 이 간격으로 다시 시도한다 (App) */
export const REJOIN_EVERY_MS = 3000
/** 처음 거절된 뒤 이 시간이 지나도록 못 열면 그만두고 오류를 보여 준다. 엔진은 끊긴 연결을 30 ~ 36초 뒤에 닫는다 */
const REJOIN_MAX_MS = 60_000

/** 동시 회차 수가 차서 못 열었다는 오류인지. busy 를 붙이지 않는 예전 엔진(12/23 이전 배포)은 문구로 알아본다 */
function isBusy(msg: EngineError): boolean {
  return msg.during === 'session.start' && (msg.busy === true || msg.message.includes('다른 사람이 쓰고 있습니다'))
}

const LOST_MESSAGE =
  '이제 이 화면에서는 자막을 보낼 수 없습니다. 그사이 다른 사람이 회차를 열었거나 엔진이 다시 켜졌습니다. 이어 하려면 시작 화면에서 새로 시작하세요'

/** 음성인식이 멈춰 있고 이 회차에서는 다시 켜지지 않음: 회차를 못 열었거나 시간 제한으로 멈춤. 엔진이 조용한 것이 당연하다 */
export function isStopped({ error }: Pick<EngineState, 'error'>): boolean {
  return error !== null && error.during !== 'recognize'
}

/** 엔진에 이 회차가 열려 있지 않음: 처음 시작이 거절됐거나, 이어 열기가 끝내 거절돼 다른 사람이 쓰고 있음. 이때 session.end 를
 *  보내면 예전 엔진은 지금 쓰고 있는 사람의 관객 화면을 '끝'으로 바꾼다 (12/23) */
export function notOurs({ error, resuming }: EngineState): boolean {
  return error?.during === 'session.start' && (!resuming || isBusy(error))
}

/** 이번 회차의 이탈 한 건. since(이탈 시작 시각)로 시작 알림과 복귀 알림을 묶는다. */
export interface DeviationLogEntry {
  since: number
  /** 화면 시계로 본 시작 시각 (처음 알림을 받은 시각 - elapsed_ms). elapsed_ms 를 안 보내는 엔진이면 없음 */
  startedAt?: number
  deviationType: DeviationType
  /** 아직 이탈 중이거나, 위치를 모르는 채 닫았으면 (resumed) null */
  returnCueId: number | null
  /** 복귀 알림을 받은 시각. 아직 이탈 중이면 null */
  returnedAt: number | null
  /** 약한 알림 ('확인 필요') */
  soft: boolean
}

/** 시작한 것으로 본 시각보다 이만큼 앞에 받은 인식까지 모은다. 이탈 첫 말의 인식과 그 뒤의 알림이 닿는 데 걸린 시간이 조금씩 달라서,
 *  딱 맞추면 첫 말이 빠질 수 있다. 앞 결과는 보통 1초쯤 앞이라 앞 대사는 안 들어온다 */
const START_MARGIN_MS = 300

/** 화면 시계로 본 이탈 시작 시각 */
export const startedAt = (e: DeviationLogEntry): number => e.startedAt ?? e.since

/** 이 이탈의 말로 모으기 시작할 시각. since 는 엔진 시계라 화면이 받은 시각과 견주면, 두 컴퓨터의 시계가 0.2초만 달라도
 *  애드리브 첫 말이 빠지거나 앞 대사가 섞였다 (12/23) */
export const heardFrom = (log: DeviationLogEntry[], since: number): number => {
  const e = log.find((x) => x.since === since)
  return e?.startedAt === undefined ? since : e.startedAt - START_MARGIN_MS
}

/** 인식 결과 한 번: 엔진이 고른 큐와 실제로 들린 글자. '추정 위치 / 실제 대사' 기록에 쓴다. */
export interface RecognitionEntry {
  /** 받은 시각 (epoch ms) */
  at: number
  /** 발화 시각 추정 (받은 시각 - 처리 지연) */
  heardAt: number
  cueId: number
  confidence: number
  transcript: string
}

/** 실제로 들은 줄과 그 신뢰도. 엔진이 화면 줄을 한 줄 앞당겨 보내면(lead: whisper 의 lead_pace) 화면 줄은 배우가 아직 말하지 않은 줄이고,
 *  들은 줄은 그 앞 줄이다. 아니면 둘이 같다. 화면에 띄우는 줄은 cue_id(손으로는 들은 줄을 보낸 뒤에 보냄), 자동 넘기기 · 불확실 판단 · 이어 열기 · 기록은 이 줄로 한다 */
export function heardLine(p: PositionUpdate): { cueId: number; confidence: number; ahead: boolean } {
  return p.lead && p.heard_id !== undefined && p.heard_confidence !== undefined
    ? { cueId: p.heard_id, confidence: p.heard_confidence, ahead: true }
    : { cueId: p.cue_id, confidence: p.confidence, ahead: false }
}

/** 화면에 남겨 둘 인식 결과 수 (오래된 것부터 버림) */
const RECOGNITION_LOG_MAX = 300

export interface EngineState {
  connection: Connection
  /** 연결이 열린 횟수. 회차 중에 늘면 끊겼다 다시 붙은 것 (App 이 회차를 이어서 연다) */
  opens: number
  position: PositionUpdate | null
  /** 마지막으로 확실했던(신뢰도가 '불확실' 기준 이상인) 줄. 불확실한 줄은 엔진이 애드리브를 다음 줄로 잘못 알아들은 것일 수 있다 */
  sureCueId?: number | null
  /** 지나간 줄: 지금 위치로 오면서 화면에 안 뜨고 지나간 줄. 위치가 다시 바뀌면 그 이동의 것으로 바뀐다 */
  passedIds: number[]
  /** 가장 최근 이탈 알림. 복귀하면 return_cue_id가 채워진 상태로 남는다. */
  deviation: DeviationAlert | null
  /** deviation을 받은 시각 (epoch ms). 복귀 알림이면 복귀 시각이 된다. */
  deviationAt: number | null
  /** 이번 회차의 이탈 기록. 오래된 것부터 */
  deviationLog: DeviationLogEntry[]
  /** 이번 회차의 인식 결과 기록. 오래된 것부터 */
  recognitionLog: RecognitionEntry[]
  input: InputStatus | null
  /** (2단계) 송출 프로그램이 마지막으로 송출한 큐 */
  onAir: CueOnAir | null
  /** 마지막으로 메시지를 받은 시각 (epoch ms) */
  lastMessageAt: number | null
  /** 가장 최근 엔진 오류와 받은 시각 */
  error: (EngineError & { at: number }) | null
  /** 이 회차를 끊겼다 이어서 열었는지. 그 뒤에 온 '동시 회차' 거절은 이어 열기가 거절된 것이다 */
  resuming?: boolean
  /** 이어 열기가 '동시 회차'로 거절돼 다시 시도하는 중이면 처음 거절된 시각과 가장 최근에 거절된 시각 */
  rejoin?: { since: number; at: number } | null
  /** 송출 번호별로 나갔는지. 답할 줄 모르는 엔진에 보낸 것은 바로 '나감' (delivery.ts 의 deliveryOf 로 봄) */
  sends?: Record<number, Delivery>
  /** 마지막으로 나간 것이 확인된 송출 번호 (지금 관객 화면에 있는 것) */
  airing?: number | null
}

const initialState: EngineState = {
  connection: 'connecting',
  opens: 0,
  position: null,
  sureCueId: null,
  passedIds: [],
  deviation: null,
  deviationAt: null,
  deviationLog: [],
  recognitionLog: [],
  input: null,
  onAir: null,
  lastMessageAt: null,
  error: null,
  resuming: false,
  rejoin: null,
  sends: {},
  airing: null,
}

type Action =
  | { kind: 'connection'; connection: Connection }
  | { kind: 'message'; msg: Exclude<ServerMessage, LinkPing | SendAck>; at: number }
  /** 송출을 보냄. answers = 엔진이 답할 줄 앎 */
  | { kind: 'aired'; n: number; answers: boolean }
  | { kind: 'answer'; n: number; delivery: Delivery }
  | { kind: 'reset' }
  | { kind: 'resumed'; at: number }

function reducer(state: EngineState, action: Action): EngineState {
  switch (action.kind) {
    case 'connection':
      return {
        ...state,
        connection: action.connection,
        opens: state.opens + (action.connection === 'open' ? 1 : 0),
        rejoin: null,
        // 답을 받기 전에 끊긴 송출은 나갔는지 알 수 없다. 다시 붙어도 답은 오지 않는다
        sends: action.connection === 'open' ? state.sends : unanswered(state.sends),
      }
    case 'aired': {
      const sends = { ...state.sends, [action.n]: { status: action.answers ? 'sending' : 'sent' } satisfies Delivery }
      return action.answers ? { ...state, sends } : { ...state, sends, airing: action.n }
    }
    case 'answer': {
      const now = state.sends?.[action.n]
      // 지난 회차의 것이거나, 2초가 지난 것으로 바꾸려는데 이미 답이 왔음
      if (!now || (action.delivery.status === 'unsure' && now.status !== 'sending')) return state
      const airing = action.delivery.status === 'sent' ? action.n : state.airing
      const sends = { ...state.sends, [action.n]: action.delivery }
      // 멈춘 뒤 손으로 보내던 화면이 더는 관객 화면의 주인이 아님. '계속 손으로 보낼 수 있습니다' 안내를 그대로 두지 않는다
      const lost = action.delivery.why === 'no-session' && isStopped(state) && !notOurs(state)
      const error = lost && state.error ? { ...state.error, message: LOST_MESSAGE, at: action.delivery.at ?? state.error.at } : state.error
      return { ...state, sends, airing, error }
    }
    case 'reset':
      // 다시 잇는 중이었으면 그만둔다 (연결은 열려 있음)
      return { ...initialState, connection: state.connection === 'rejoining' ? 'open' : state.connection, opens: state.opens }
    case 'resumed': {
      const next = state.resuming ? state : { ...state, resuming: true }
      // 이어서 연 회차는 끊기기 전 이탈을 모르므로 화면에서 닫는다 (약한 알림으로 닫아 복귀 강조 · 추천 고정은 안 함)
      const open = state.deviation !== null && state.deviation.return_cue_id === null
      if (!open || !state.deviation) return next
      const { since } = state.deviation
      if (!state.position) {
        const deviationLog = state.deviationLog.map((e) => (e.since === since ? { ...e, returnedAt: action.at } : e))
        return { ...next, deviation: null, deviationAt: null, deviationLog }
      }
      const closed: DeviationAlert = { ...state.deviation, return_cue_id: heardLine(state.position).cueId, soft: true }
      return { ...next, deviation: closed, deviationAt: action.at, deviationLog: logDeviation(state.deviationLog, closed, action.at) }
    }
    case 'message': {
      const { msg, at } = action
      // 이어 열기가 '동시 회차'로 거절됨: 엔진이 예전 연결의 회차를 아직 닫지 않았을 수 있다 (같은 화면을 넘겨받지 못하는
      // 예전 엔진, 예전 연결이 회차를 여는 중). 바로 끝내지 않고 App 이 REJOIN_EVERY_MS 마다 다시 보낸다
      if (msg.type === 'engine.error' && state.resuming && isBusy(msg)) {
        const since = state.rejoin?.since ?? at
        if (at - since < REJOIN_MAX_MS) {
          return { ...state, lastMessageAt: at, connection: 'rejoining', rejoin: { since, at } }
        }
      }
      // 그 밖의 메시지가 오면 다시 잇기는 끝난 것: 회차가 열렸거나(거절한 엔진은 아무것도 안 보냄), 시간이 다 돼 그만둠
      const connection: Connection = state.connection === 'rejoining' ? 'open' : state.connection
      const next = { ...state, lastMessageAt: at, connection, rejoin: null }
      switch (msg.type) {
        case 'position.update': {
          // 같은 줄에 머무는 갱신에는 지나간 줄이 없으므로, 위치가 바뀔 때만 그 이동의 지나간 줄로 바꾼다
          const moved = msg.cue_id !== state.position?.cue_id
          const passedIds = moved ? (msg.passed_ids ?? []) : state.passedIds
          const heard = heardLine(msg)
          const sureCueId = heard.confidence >= DEFAULT_ALERT_THRESHOLD ? heard.cueId : state.sureCueId
          return { ...next, position: msg, sureCueId, passedIds, recognitionLog: logRecognition(state.recognitionLog, msg, at) }
        }
        case 'deviation.alert':
          return { ...next, deviation: msg, deviationAt: at, deviationLog: logDeviation(state.deviationLog, msg, at) }
        case 'input.status':
          return { ...next, input: msg }
        case 'cue.onair':
          return { ...next, onAir: msg }
        case 'engine.error':
          return { ...next, error: { ...msg, at } }
      }
    }
  }
}

/** 끊기면 답을 못 받은 송출은 나갔는지 모르게 된다. 못 나간 것의 시각(at)도 지운다: 새로 붙은 뒤에는 저절로 다시 보내지 않게 (delivery.ts canRetry) */
function unanswered(sends: EngineState['sends']): EngineState['sends'] {
  if (!sends || !Object.values(sends).some((d) => d.status === 'sending' || d.at !== undefined)) return sends
  return Object.fromEntries(Object.entries(sends).map(([n, d]) => [n, d.status === 'sending' ? { status: 'unsure' as const } : { ...d, at: undefined }]))
}

/** 인식 글자가 있는 위치 갱신만 남긴다. 직전과 같은 큐·같은 글자면 건너뛴다. */
function logRecognition(log: RecognitionEntry[], msg: PositionUpdate, at: number): RecognitionEntry[] {
  const transcript = msg.transcript?.trim()
  if (!transcript) return log
  const { cueId, confidence } = heardLine(msg)
  const last = log[log.length - 1]
  if (last && last.cueId === cueId && last.transcript === transcript) return log
  const entry: RecognitionEntry = {
    at,
    heardAt: at - msg.latency_ms,
    cueId,
    confidence,
    transcript,
  }
  return [...log, entry].slice(-RECOGNITION_LOG_MAX)
}

/** 시작 알림이면 새 기록을 더하고, 복귀 알림이면 같은 since의 기록을 채운다 */
function logDeviation(log: DeviationLogEntry[], msg: DeviationAlert, at: number): DeviationLogEntry[] {
  const i = log.findIndex((e) => e.since === msg.since)
  // 같은 이탈의 다음 알림이 와도 시작 시각은 처음 정한 그대로 (고르던 애드리브 후보가 바뀌지 않게)
  const started = log[i]?.startedAt ?? (msg.elapsed_ms === undefined ? undefined : at - msg.elapsed_ms)
  const entry: DeviationLogEntry = {
    since: msg.since,
    ...(started !== undefined && { startedAt: started }),
    deviationType: msg.deviation_type,
    returnCueId: msg.return_cue_id,
    returnedAt: msg.return_cue_id === null ? null : at,
    soft: msg.soft ?? false,
  }
  if (i === -1) return [...log, entry]
  // 이미 복귀한 기록을 늦게 온 시작 알림이 덮어쓰지 않게 한다 (아직 이탈 중이면 약한 알림 → 이탈 알림으로 바꿈)
  if (msg.return_cue_id === null && log[i].returnedAt !== null) return log
  return log.map((e, j) => (j === i ? entry : e))
}

const RETRY_MIN_MS = 1000
const RETRY_MAX_MS = 5000

// 전달만 멈춘 연결 알아채기. 와이파이에서 패킷만 사라지면 연결은 열린 채라 풀릴 때까지 onclose 가 안 온다. 그동안 '보냄'으로 보인
// 송출이 사라지거나, 풀린 뒤 한꺼번에 나갔다 (QA 12/23). 엔진이 1초마다 보내는 link.ping 이 끊기면 화면이 먼저 버리고 새로 붙는다
/** 이 시간 동안 아무것도 안 오면 멈춘 것으로 본다. 2 ~ 3초 끊김은 TCP 가 스스로 잇지만, 5초를 넘으면 다시 보내는 간격이
 *  벌어져(4.8 → 9.6초) 새로 붙는 쪽이 빠르다. 신호 여섯 번을 잇달아 놓친 것이라 멀쩡한 연결에서는 안 생긴다 */
const QUIET_MS = 6000
const QUIET_CHECK_MS = 1000
/** 다시 붙는 연결이 이 시간 안에 안 열리면 버리고 다시 시도한다 (멈춘 동안 새로 붙으려 하면 열리지도 닫히지도 않음) */
const CONNECT_MS = 8000
/** 송출 답이 이만큼 안 오면 '안 나갔을 수 있어요'로 바꾼다 (같은 컴퓨터에서는 0.1초쯤에 옴. 늦게라도 답이 오면 그것으로 바꿈) */
const ANSWER_MS = 2000

/** 엔진과 WebSocket으로 연결하고, 받은 메시지를 화면용 상태로 모은다. 끊기면 자동으로 다시 연결한다. */
// attempt 가 바뀌면 주소가 같아도 새로 연결한다 (틀린 접속 코드로 '연결'을 다시 누른 때)
export function useEngine(url: string = ENGINE_URL, attempt = 0) {
  const [state, dispatch] = useReducer(reducer, initialState)
  const socketRef = useRef<WebSocket | null>(null)
  const reconnectRef = useRef<() => void>(() => {})
  /** 이 엔진이 link.ping 을 보내고 송출에 답할 줄 아는지, 지금 연결에서 마지막으로 받은 link.ping 의 t */
  const link = useRef<{ answers: boolean; seen: number | null }>({ answers: false, seen: null })
  const sendCount = useRef(0)
  /** 보냈는데 아직 답이 없는(또는 끊겨서 못 보낸) 회차 종료. 다시 붙으면 보낸다 */
  const ending = useRef<SessionEnd | null>(null)
  const answerTimers = useRef(new Map<number, ReturnType<typeof setTimeout>>())

  useEffect(() => {
    let retryMs = RETRY_MIN_MS
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let disposed = false
    let connectTimer: ReturnType<typeof setTimeout> | undefined
    // link.ping 을 모르는 엔진이면 예전처럼 브라우저가 끊겼다고 할 때까지 기다린다
    link.current = { answers: false, seen: null }
    /** 신호가 한 번도 안 온 채 버린 연결이 잇달아 몇 번인지. 두 번이면 예전 엔진으로 바뀐 것으로 보고 더 버리지 않는다 */
    let mute = 0
    /** 지금 연결에서 마지막으로 무엇이든 받은 때 (performance.now). 신호를 기다리지 않는 연결이면 null */
    let heardAt: number | null = null
    /** 조용한 것을 한 번 봤음. 화면이 멈췄다 깨어나면 쌓인 메시지보다 이 확인이 먼저 돌 수 있어 한 번 더 보고 버린다 */
    let suspect = false

    const retry = () => {
      dispatch({ kind: 'connection', connection: 'closed' })
      retryTimer = setTimeout(connect, retryMs)
      retryMs = Math.min(retryMs * 2, RETRY_MAX_MS)
    }
    /** 이 연결을 더 보지 않는다. 늦게 온 메시지 · 닫힘이 새 연결의 상태를 바꾸지 않게 손을 다 뗀다 */
    const abandon = (ws: WebSocket) => {
      ws.onopen = ws.onmessage = ws.onclose = null
      ws.close()
      clearTimeout(connectTimer)
      if (socketRef.current === ws) socketRef.current = null
      heardAt = null
      suspect = false
    }

    const connect = () => {
      dispatch({ kind: 'connection', connection: 'connecting' })
      const ws = new WebSocket(url)
      socketRef.current = ws
      heardAt = null
      link.current.seen = null
      if (link.current.answers) {
        connectTimer = setTimeout(() => {
          abandon(ws)
          retry()
        }, CONNECT_MS)
      }

      ws.onopen = () => {
        clearTimeout(connectTimer)
        retryMs = RETRY_MIN_MS
        if (link.current.answers) heardAt = performance.now()
        ws.send(JSON.stringify({ type: 'link.hello', client_id: CLIENT_ID } satisfies ClientMessage))
        dispatch({ kind: 'connection', connection: 'open' })
      }
      ws.onmessage = (event) => {
        const msg = parseServerMessage(String(event.data))
        suspect = false
        if (heardAt !== null) heardAt = performance.now()
        if (msg?.type === 'link.ping') {
          // 이 연결의 첫 신호: 엔진이 답할 줄 아는 것을 알았으니, 끊긴 동안 누른 회차 종료를 이제 보낸다
          if (link.current.seen === null && ending.current) ws.send(JSON.stringify(ending.current))
          link.current = { answers: true, seen: msg.t }
          heardAt = performance.now()
          mute = 0
        } else if (msg?.type === 'send.ack') {
          if (msg.n === ending.current?.n) ending.current = null
          dispatch({ kind: 'answer', n: msg.n, delivery: msg.sent ? { status: 'sent' } : { status: 'failed', why: msg.why, at: Date.now() } })
        } else if (msg) dispatch({ kind: 'message', msg, at: Date.now() })
        else console.warn('[engine] 알 수 없는 메시지', event.data)
      }
      ws.binaryType = 'arraybuffer'
      ws.onclose = (event) => {
        clearTimeout(connectTimer)
        if (socketRef.current === ws) socketRef.current = null
        heardAt = null
        if (disposed) return
        if (event.code === CLOSE_DENIED || event.code === CLOSE_TAKEN) {
          dispatch({ kind: 'connection', connection: event.code === CLOSE_DENIED ? 'denied' : 'taken' })
          return
        }
        retry()
      }
    }

    connect()
    const quietTimer = setInterval(() => {
      const ws = socketRef.current
      if (!ws || heardAt === null || performance.now() - heardAt < QUIET_MS) return
      if (!suspect) {
        suspect = true
        return
      }
      console.warn('[engine] 연결은 열려 있는데 신호가 끊겨 새로 붙음')
      if (link.current.seen === null && ++mute >= 2) link.current.answers = false
      abandon(ws)
      connect()
    }, QUIET_CHECK_MS)
    // 같은 탭에서 다른 주소로 가면 크롬이 떠난 페이지를 연결째 재워 두어 회차가 계속 살아 있고, 다시 연 화면이 '다른 사람이 쓰고
    // 있습니다'로 막혔다 (12/24, 60초 넘게). 떠날 때 연결을 닫아 자리를 비운다. 뒤로 와서 페이지가 깨어나면 끊긴 때처럼 다시 붙어 이어 연다
    const leave = () => {
      if (!socketRef.current) return
      abandon(socketRef.current)
      retry()
    }
    window.addEventListener('pagehide', leave)
    reconnectRef.current = () => {
      if (disposed || socketRef.current) return
      clearTimeout(retryTimer)
      connect()
    }
    return () => {
      disposed = true
      window.removeEventListener('pagehide', leave)
      clearTimeout(retryTimer)
      clearTimeout(connectTimer)
      clearInterval(quietTimer)
      socketRef.current?.close()
      socketRef.current = null
    }
  }, [url, attempt])

  /** 엔진으로 메시지 전송. 연결이 안 돼 있으면 false */
  const send = useCallback((msg: ClientMessage): boolean => {
    const ws = socketRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return false
    if (msg.type === 'session.start') ending.current = null // 새 회차를 열면 지난 회차의 종료는 필요 없다
    ws.send(JSON.stringify(msg))
    return true
  }, [])

  /** 회차를 끝낸다. 끊겨 있거나 답이 오기 전에 끊기면 다시 붙은 뒤 한 번 더 보낸다: 예전에는 끊긴 동안 누르면 관객 화면이
   *  마지막 자막에 머물렀음 (QA 12/23). 답할 줄 모르는 엔진이면 예전처럼 지금 한 번만 (그 엔진은 다른 사람의 관객 화면도 끝내서) */
  const endShow = useCallback(
    (showId: string) => {
      const msg: SessionEnd = { type: 'session.end', show_id: showId, client_id: CLIENT_ID }
      const n = ++sendCount.current
      const sent = send(link.current.answers ? { ...msg, n } : msg)
      ending.current = sent && !link.current.answers ? null : { ...msg, n }
    },
    [send],
  )

  /** 관객에게 나가는 것을 보낸다. 송출 번호를 돌려주고, 연결이 안 돼 있으면 null. 나갔는지는 state.sends 에 번호로 들어온다.
   *  again = 다시 보내는 송출의 번호 (같은 번호로 다시 보내서 상태가 이어짐) */
  const air = useCallback(
    (msg: SubtitleSend | CueSend | ScreenClear, again?: number): number | null => {
      const { answers, seen } = link.current
      const n = again ?? sendCount.current + 1
      if (!send(answers ? { ...msg, n, ...(seen !== null && { seen }) } : msg)) return null
      sendCount.current = Math.max(sendCount.current, n)
      dispatch({ kind: 'aired', n, answers })
      clearTimeout(answerTimers.current.get(n))
      if (answers) answerTimers.current.set(n, setTimeout(() => dispatch({ kind: 'answer', n, delivery: { status: 'unsure', at: Date.now() } }), ANSWER_MS))
      return n
    },
    [send],
  )

  /** 브라우저 소리 입력 회차에서 소리 조각(PCM16)을 보냄. 연결이 안 돼 있으면 버림 */
  const sendAudio = useCallback((pcm: ArrayBuffer) => {
    const ws = socketRef.current
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm)
  }, [])

  /** 회차를 새로 시작할 때 이전 회차 상태를 비운다 */
  const reset = useCallback(() => dispatch({ kind: 'reset' }), [])

  /** 끊긴 회차를 이어서 열었을 때: 그 전에 열려 있던 이탈 알림을 닫는다 */
  const resumed = useCallback((at: number) => dispatch({ kind: 'resumed', at }), [])

  /** 다시 연결하지 않는 상태(taken)에서 새로 연결한다 (회차를 끝내고 시작 화면으로 돌아갈 때) */
  const reconnect = useCallback(() => reconnectRef.current(), [])

  return { state, send, air, endShow, sendAudio, reset, resumed, reconnect }
}
