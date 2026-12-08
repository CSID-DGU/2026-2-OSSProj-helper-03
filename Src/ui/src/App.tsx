import { useEffect, useRef, useState } from 'react'
import type { SentSubtitle } from './assist/AdlibPanel'
import { AssistScreen } from './assist/AssistScreen'
import type { SendMode } from './assist/SendPanel'
import { PopupScreen } from './popup/PopupScreen'
import { captureErrorMessage, startCapture, type Capture } from './browserAudio'
import type { Cue } from './cues'
import { isBrowserInput, wireInput, type InputChoice } from './inputs'
import type { SubtitleSource } from './protocol'
import { DEFAULT_ALERT_THRESHOLD } from './settings'
import { teamShortcuts } from './shortcuts'
import { StartPanel, type StartRequest } from './StartPanel'
import { engineUrl, useEngine } from './useEngine'

interface Show {
  name: string
  cueFile: string
  cues: Cue[]
  /** 큐 파일 내용 (끊겼다 이어서 열 때 다시 보냄) */
  csv?: string
  input: InputChoice
  /** 회차 시작 시각 (epoch ms). 경과 시간 표시용 */
  startedAt: number
}

const CODE_KEY = 'helper.code'

/** 접속 코드: 주소의 ?code= 가 먼저, 없으면 지난번에 쓴 코드 */
function initialCode(): string {
  const fromUrl = new URLSearchParams(window.location.search).get('code')
  if (fromUrl) return fromUrl
  try {
    return localStorage.getItem(CODE_KEY) ?? ''
  } catch {
    return ''
  }
}

export default function App() {
  const [code, setCode] = useState(initialCode)
  const { state, send, sendAudio, reset, resumed } = useEngine(engineUrl(code))
  const [show, setShow] = useState<Show | null>(null)
  const [startError, setStartError] = useState<string | null>(null)
  /** 팀 화면(예전 넓은 보조 화면). 기본은 오퍼레이터 팝업 화면 */
  const [teamView, setTeamView] = useState(false)
  /** 음성인식 중인지. 오퍼레이터가 멈추면 소리를 보내지 않는다 (요금 절약) */
  const [listening, setListening] = useState(true)
  const listeningRef = useRef(true)
  const capture = useRef<Capture | null>(null)
  // 두 화면이 같이 쓰는 것 (회차마다 처음으로). 예전에는 팀 화면 안에 있어서 팝업에 다녀오면 자동 넘기기가 수동으로 돌아가고
  // 송출 기록이 지워졌음 (↓ 다음 줄이 첫 줄로 돌아감). 이제 두 화면을 같이 켜 두고 보이는 쪽만 바꾼다
  /** 자막 넘기기 수동 / 자동 (팀 화면에서 켬. 팝업을 보는 동안에도 자동 송출은 계속) */
  const [sendMode, setSendMode] = useState<SendMode>('manual')
  /** 이번 회차에 보낸 임시 자막 (어느 화면에서 보냈든) */
  const [subtitles, setSubtitles] = useState<SentSubtitle[]>([])
  /** 인식된 애드리브를 송출한 때의 마지막 인식 시각, 보낸 화면별로. 다른 화면의 애드리브 칸은 그 전 인식을 뺀다 (두 번 송출 막기).
   *  팝업에서 후보 하나만 보내면 그 후보가 끝나는 인식까지만 (팝업에는 뒤 후보가 남으므로 팝업 자신에게는 안 넘김) */
  const [adlibConsumed, setAdlibConsumed] = useState({ popup: 0, team: 0 })
  /** 회차 번호. 소리 받기 준비가 끝나기 전에 회차를 끝냈으면 늦게 준비된 것을 바로 멈춘다 */
  const run = useRef(0)
  /** 이 회차를 연(또는 이어서 연) 연결이 몇 번째 연결인지. 연결이 다시 열리면 회차를 이어서 연다 */
  const sessionOpens = useRef(0)
  /** 이어서 열어도 되는지: 시작 실패 · 시간 제한으로 서버가 멈춘 회차는 다시 열지 않는다 */
  const resumable = useRef(false)

  const stopCapture = () => {
    capture.current?.stop()
    capture.current = null
  }

  const changeCode = (next: string) => {
    try {
      localStorage.setItem(CODE_KEY, next)
    } catch {
      // 저장이 막혀 있어도 이번 접속에는 지장 없음
    }
    setCode(next)
  }

  // 팝업 · 시작 화면은 밝게, 팀 화면만 어둡게. 팀 화면 단축키는 팀 화면이 보일 때만
  const dark = show !== null && teamView
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    teamShortcuts.on = dark
  }, [dark])

  const sendSubtitle = (by: 'popup' | 'team') => (text: string, source: SubtitleSource, upTo?: number) => {
    send({ type: 'subtitle.send', text, source })
    setSubtitles((list) => [...list, { at: Date.now(), text, source }])
    if (source !== 'recognized') return
    const at = upTo ?? state.recognitionLog[state.recognitionLog.length - 1]?.at ?? Date.now()
    setAdlibConsumed((c) => ({ ...c, [by]: Math.max(c[by], at) }))
  }

  /** 음성인식 멈춤 / 다시 듣기. 브라우저 소리는 여기서 보내기를 멈추고, 서버 마이크 · 녹음은 엔진이 멈춘다 */
  const listen = (on: boolean) => {
    listeningRef.current = on
    setListening(on)
    capture.current?.setPaused(!on)
    send({ type: 'listen.set', on })
  }

  const start = (req: StartRequest) => {
    reset()
    setStartError(null)
    listeningRef.current = true
    setListening(true)
    setSendMode('manual')
    setSubtitles([])
    setAdlibConsumed({ popup: 0, team: 0 })
    const id = ++run.current
    sessionOpens.current = state.opens
    resumable.current = true
    const sent = send({
      type: 'session.start',
      show_id: req.name,
      cue_file: req.cueFile,
      cue_csv: req.csv,
      input: wireInput(req.input),
    })
    if (!sent) return
    setShow({ name: req.name, cueFile: req.cueFile, cues: req.cues, csv: req.csv, input: req.input, startedAt: Date.now() })
    if (isBrowserInput(req.input)) {
      const source = req.input === 'browser-file' && req.audioFile ? { kind: 'file' as const, file: req.audioFile } : { kind: 'mic' as const }
      // 버튼을 누른 그 순간에 시작해야 브라우저가 소리 재생 · 마이크를 허락한다
      startCapture(source, sendAudio)
        .then((c) => {
          if (run.current === id) {
            capture.current = c
            c.setPaused(!listeningRef.current) // 준비되는 사이에 멈춤을 눌렀으면
          } else c.stop()
        })
        .catch((e) => {
          if (run.current !== id) return
          send({ type: 'session.end', show_id: req.name })
          setShow(null)
          setStartError(captureErrorMessage(e))
        })
    }
  }

  const end = () => {
    run.current++
    stopCapture()
    if (show) send({ type: 'session.end', show_id: show.name })
    setShow(null)
  }

  // 회차를 못 열었거나 시간 제한으로 멈추면 소리 보내기도 멈춘다 (이어서 열지도 않음)
  const errorDuring = state.error?.during
  useEffect(() => {
    if (errorDuring === 'session.start' || errorDuring === 'limit') {
      stopCapture()
      resumable.current = false
    }
  }, [errorDuring, state.error?.at])

  // 회차 중에 연결이 다시 열리면 같은 회차를 마지막 위치에서 이어서 연다. 배포본(Cloud Run --timeout 3600)은 WebSocket 을
  // 1시간에 끊고 서버는 끊길 때 회차를 닫아서, 예전에는 1시간 뒤 '엔진 응답이 늦어요'만 뜨고 추적이 멈췄음.
  // 화면 상태(인식 · 이탈 기록, 보낸 자막, 자동 넘기기)는 그대로 두고, 음성인식을 멈춰 뒀으면 다시 멈춘다
  const latest = useRef({ show, cueId: state.position?.cue_id ?? null })
  useEffect(() => {
    latest.current = { show, cueId: state.position?.cue_id ?? null }
  })
  useEffect(() => {
    const { show: s, cueId } = latest.current
    if (!s || !resumable.current || state.opens <= sessionOpens.current) return
    sessionOpens.current = state.opens
    const sent = send({
      type: 'session.start',
      show_id: s.name,
      cue_file: s.cueFile,
      cue_csv: s.csv,
      input: wireInput(s.input),
      resume: true,
      resume_cue_id: cueId,
    })
    if (!sent) return
    resumed(Date.now())
    if (!listeningRef.current) send({ type: 'listen.set', on: false })
  }, [state.opens, send, resumed])

  // 화면을 닫을 때
  useEffect(() => stopCapture, [])

  if (!show) {
    return (
      <StartPanel connection={state.connection} code={code} onCode={changeCode} error={startError} onStart={start} />
    )
  }

  // 두 화면을 같이 켜 두고 보이는 쪽만 바꾼다 (display: contents 라서 감싼 div 가 배치에 끼지 않음)
  return (
    <>
      <div style={{ display: teamView ? 'none' : 'contents' }}>
        <PopupScreen
          showName={show.name}
          cues={show.cues}
          input={show.input}
          startedAt={show.startedAt}
          engine={state}
          listening={listening}
          onListen={listen}
          onSendSubtitle={sendSubtitle('popup')}
          onSay={(text) => send({ type: 'test.say', text })}
          onEnd={end}
          onTeamView={() => setTeamView(true)}
          autoSend={sendMode === 'auto'}
          onAutoOff={() => setSendMode('manual')}
          adlibConsumedAt={adlibConsumed.team}
        />
      </div>
      <div style={{ display: teamView ? 'contents' : 'none' }}>
        <AssistScreen
          onSimpleView={() => setTeamView(false)}
          showName={show.name}
          cues={show.cues}
          input={show.input}
          startedAt={show.startedAt}
          engine={state}
          threshold={DEFAULT_ALERT_THRESHOLD}
          onEnd={end}
          onSay={(text) => send({ type: 'test.say', text })}
          onSendSubtitle={sendSubtitle('team')}
          onJump={(cueId) => send({ type: 'position.set', cue_id: cueId })}
          onSendCue={(cueId, auto) => send({ type: 'cue.send', cue_id: cueId, auto })}
          onClearScreen={() => send({ type: 'screen.clear' })}
          onDismissDeviation={(since) => send({ type: 'deviation.dismiss', since })}
          mode={sendMode}
          onMode={setSendMode}
          sent={subtitles}
          listening={listening}
          onListen={listen}
          adlibConsumedAt={adlibConsumed.popup}
          active={teamView}
        />
      </div>
    </>
  )
}
