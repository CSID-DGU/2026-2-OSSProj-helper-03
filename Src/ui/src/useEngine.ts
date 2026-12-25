import { useCallback, useEffect, useReducer, useRef } from 'react'
import {
  parseServerMessage,
  type ClientMessage,
  type CueOnAir,
  type DeviationAlert,
  type DeviationType,
  type EngineError,
  type InputStatus,
  type PositionUpdate,
  type ServerMessage,
} from './protocol'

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

/** denied: 서버가 접속 코드가 틀렸다고 연결을 닫음 (다시 연결하지 않음) */
export type Connection = 'connecting' | 'open' | 'closed' | 'denied'

/** 서버가 접속 코드가 틀렸을 때 닫는 코드 (server/main.py) */
const CLOSE_DENIED = 4401

/** 이번 회차의 이탈 한 건. since(이탈 시작 시각)로 시작 알림과 복귀 알림을 묶는다. */
export interface DeviationLogEntry {
  since: number
  deviationType: DeviationType
  /** 아직 이탈 중이거나, 위치를 모르는 채 닫았으면 (resumed) null */
  returnCueId: number | null
  /** 복귀 알림을 받은 시각. 아직 이탈 중이면 null */
  returnedAt: number | null
  /** 약한 알림 ('확인 필요') */
  soft: boolean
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

/** 화면에 남겨 둘 인식 결과 수 (오래된 것부터 버림) */
const RECOGNITION_LOG_MAX = 300

export interface EngineState {
  connection: Connection
  /** 연결이 열린 횟수. 회차 중에 늘면 끊겼다 다시 붙은 것 (App 이 회차를 이어서 연다) */
  opens: number
  position: PositionUpdate | null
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
}

const initialState: EngineState = {
  connection: 'connecting',
  opens: 0,
  position: null,
  passedIds: [],
  deviation: null,
  deviationAt: null,
  deviationLog: [],
  recognitionLog: [],
  input: null,
  onAir: null,
  lastMessageAt: null,
  error: null,
}

type Action =
  | { kind: 'connection'; connection: Connection }
  | { kind: 'message'; msg: ServerMessage; at: number }
  | { kind: 'reset' }
  | { kind: 'resumed'; at: number }

function reducer(state: EngineState, action: Action): EngineState {
  switch (action.kind) {
    case 'connection':
      return { ...state, connection: action.connection, opens: state.opens + (action.connection === 'open' ? 1 : 0) }
    case 'reset':
      return { ...initialState, connection: state.connection, opens: state.opens }
    case 'resumed': {
      // 이어서 연 회차는 끊기기 전 이탈을 모르므로 화면에서 닫는다 (약한 알림으로 닫아 복귀 강조 · 추천 고정은 안 함)
      const open = state.deviation !== null && state.deviation.return_cue_id === null
      if (!open || !state.deviation) return state
      const { since } = state.deviation
      if (!state.position) {
        const deviationLog = state.deviationLog.map((e) => (e.since === since ? { ...e, returnedAt: action.at } : e))
        return { ...state, deviation: null, deviationAt: null, deviationLog }
      }
      const closed: DeviationAlert = { ...state.deviation, return_cue_id: state.position.cue_id, soft: true }
      return { ...state, deviation: closed, deviationAt: action.at, deviationLog: logDeviation(state.deviationLog, closed, action.at) }
    }
    case 'message': {
      const { msg, at } = action
      const next = { ...state, lastMessageAt: at }
      switch (msg.type) {
        case 'position.update': {
          // 같은 줄에 머무는 갱신에는 지나간 줄이 없으므로, 위치가 바뀔 때만 그 이동의 지나간 줄로 바꾼다
          const moved = msg.cue_id !== state.position?.cue_id
          const passedIds = moved ? (msg.passed_ids ?? []) : state.passedIds
          return { ...next, position: msg, passedIds, recognitionLog: logRecognition(state.recognitionLog, msg, at) }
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

/** 인식 글자가 있는 위치 갱신만 남긴다. 직전과 같은 큐·같은 글자면 건너뛴다. */
function logRecognition(log: RecognitionEntry[], msg: PositionUpdate, at: number): RecognitionEntry[] {
  const transcript = msg.transcript?.trim()
  if (!transcript) return log
  const last = log[log.length - 1]
  if (last && last.cueId === msg.cue_id && last.transcript === transcript) return log
  const entry: RecognitionEntry = {
    at,
    heardAt: at - msg.latency_ms,
    cueId: msg.cue_id,
    confidence: msg.confidence,
    transcript,
  }
  return [...log, entry].slice(-RECOGNITION_LOG_MAX)
}

/** 시작 알림이면 새 기록을 더하고, 복귀 알림이면 같은 since의 기록을 채운다 */
function logDeviation(log: DeviationLogEntry[], msg: DeviationAlert, at: number): DeviationLogEntry[] {
  const entry: DeviationLogEntry = {
    since: msg.since,
    deviationType: msg.deviation_type,
    returnCueId: msg.return_cue_id,
    returnedAt: msg.return_cue_id === null ? null : at,
    soft: msg.soft ?? false,
  }
  const i = log.findIndex((e) => e.since === msg.since)
  if (i === -1) return [...log, entry]
  // 이미 복귀한 기록을 늦게 온 시작 알림이 덮어쓰지 않게 한다 (아직 이탈 중이면 약한 알림 → 이탈 알림으로 바꿈)
  if (msg.return_cue_id === null && log[i].returnedAt !== null) return log
  return log.map((e, j) => (j === i ? entry : e))
}

const RETRY_MIN_MS = 1000
const RETRY_MAX_MS = 5000

/** 엔진과 WebSocket으로 연결하고, 받은 메시지를 화면용 상태로 모은다. 끊기면 자동으로 다시 연결한다. */
// attempt 가 바뀌면 주소가 같아도 새로 연결한다 (틀린 접속 코드로 '연결'을 다시 누른 때)
export function useEngine(url: string = ENGINE_URL, attempt = 0) {
  const [state, dispatch] = useReducer(reducer, initialState)
  const socketRef = useRef<WebSocket | null>(null)

  useEffect(() => {
    let retryMs = RETRY_MIN_MS
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let disposed = false

    const connect = () => {
      dispatch({ kind: 'connection', connection: 'connecting' })
      const ws = new WebSocket(url)
      socketRef.current = ws

      ws.onopen = () => {
        retryMs = RETRY_MIN_MS
        dispatch({ kind: 'connection', connection: 'open' })
      }
      ws.onmessage = (event) => {
        const msg = parseServerMessage(String(event.data))
        if (msg) dispatch({ kind: 'message', msg, at: Date.now() })
        else console.warn('[engine] 알 수 없는 메시지', event.data)
      }
      ws.binaryType = 'arraybuffer'
      ws.onclose = (event) => {
        if (socketRef.current === ws) socketRef.current = null
        if (disposed) return
        if (event.code === CLOSE_DENIED) {
          dispatch({ kind: 'connection', connection: 'denied' })
          return
        }
        dispatch({ kind: 'connection', connection: 'closed' })
        retryTimer = setTimeout(connect, retryMs)
        retryMs = Math.min(retryMs * 2, RETRY_MAX_MS)
      }
    }

    connect()
    return () => {
      disposed = true
      clearTimeout(retryTimer)
      socketRef.current?.close()
      socketRef.current = null
    }
  }, [url, attempt])

  /** 엔진으로 메시지 전송. 연결이 안 돼 있으면 false */
  const send = useCallback((msg: ClientMessage): boolean => {
    const ws = socketRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return false
    ws.send(JSON.stringify(msg))
    return true
  }, [])

  /** 브라우저 소리 입력 회차에서 소리 조각(PCM16)을 보냄. 연결이 안 돼 있으면 버림 */
  const sendAudio = useCallback((pcm: ArrayBuffer) => {
    const ws = socketRef.current
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(pcm)
  }, [])

  /** 회차를 새로 시작할 때 이전 회차 상태를 비운다 */
  const reset = useCallback(() => dispatch({ kind: 'reset' }), [])

  /** 끊긴 회차를 이어서 열었을 때: 그 전에 열려 있던 이탈 알림을 닫는다 */
  const resumed = useCallback((at: number) => dispatch({ kind: 'resumed', at }), [])

  return { state, send, sendAudio, reset, resumed }
}
