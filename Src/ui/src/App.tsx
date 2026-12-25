import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { SentSubtitle } from './assist/AdlibPanel'
import { AssistScreen } from './assist/AssistScreen'
import type { AutoHold, SendMode } from './assist/SendPanel'
import { PopupScreen } from './popup/PopupScreen'
import { openPopoutWindow } from './popoutWindow'
import { captureErrorMessage, startCapture, type Capture } from './browserAudio'
import type { Cue } from './cues'
import { isBrowserInput, wireInput, type InputChoice } from './inputs'
import type { CueSend, ScreenClear, SubtitleSend, SubtitleSource } from './protocol'
import { DEFAULT_ALERT_THRESHOLD } from './settings'
import { teamShortcuts } from './shortcuts'
import { StartPanel, type StartRequest } from './StartPanel'
import { CLIENT_ID, REJOIN_EVERY_MS, engineUrl, heardLine, notOurs, useEngine } from './useEngine'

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

/** 연결이 이만큼 이어지면 코드가 맞은 것으로 본다. 엔진은 연결을 먼저 받고 틀린 코드면 바로 닫아서, 틀려도 잠깐은 열린다 */
const CODE_OK_MS = 1000

/** 접속 코드: 주소의 ?code= 가 먼저, 없으면 지난번에 쓴 코드.
 *  주소의 코드는 바로 주소창에서 지운다. 화면 녹화 · 캡처에 남지 않게 (12/23). 연결되기 전에는 이 창에만 두고(새로 고침 · 작은 창),
 *  연결된 뒤에 저장한다. 바로 저장하면 옛 코드가 든 주소를 눌렀을 때 저장해 둔 맞는 코드가 없어졌음 (QA 12/24).
 *  저장이 막힌 브라우저에서는 새로 고칠 때 코드를 잃으므로 주소에 그대로 둔다 */
function initialCode(): string {
  const url = new URL(window.location.href)
  const fromUrl = url.searchParams.get('code')
  try {
    if (!fromUrl) return sessionStorage.getItem(CODE_KEY) ?? localStorage.getItem(CODE_KEY) ?? ''
    sessionStorage.setItem(CODE_KEY, fromUrl)
    url.searchParams.delete('code')
    window.history.replaceState(window.history.state, '', url)
  } catch {
    // 저장이 막혀 있음
  }
  return fromUrl ?? ''
}

/** 이 창에만 둔 코드(주소로 받았거나 손으로 넣은 것)를 치운다. 맞는 코드였으면 다음에도 쓰게 저장하고, 틀렸으면 버린다 (저장해 둔 코드는 그대로) */
function settleCode(right: boolean) {
  try {
    const code = sessionStorage.getItem(CODE_KEY)
    if (code === null) return
    if (right) localStorage.setItem(CODE_KEY, code)
    sessionStorage.removeItem(CODE_KEY)
  } catch {
    // 저장이 막혀 있음
  }
}

export default function App() {
  const [code, setCode] = useState(initialCode)
  /** '연결'을 누른 횟수. 같은 코드로 다시 눌러도 새로 연결해 본다 */
  const [attempt, setAttempt] = useState(0)
  /** 손으로 코드를 넣은 횟수. 이미 붙어 있는 코드를 다시 넣었을 때도 저장하게 */
  const [typed, setTyped] = useState(0)
  const { state, send, air, endShow, sendAudio, reset, resumed, reconnect } = useEngine(engineUrl(code), attempt)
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
  /** 자막 넘기기 수동 / 자동 (어느 화면에서든 켜고 끔. 자동 송출은 팀 화면이 맡고, 팝업을 보는 동안에도 계속) */
  const [sendMode, setSendMode] = useState<SendMode>('manual')
  /** 자동인데 지금 보내지 않고 기다리는 까닭 (팀 화면이 알려 줌. 팝업 화면에도 보여 주려고) */
  const [autoHold, setAutoHold] = useState<AutoHold | null>(null)
  /** 팝업 화면을 따로 띄운 작은 창 (popoutWindow.ts). 떠 있는 동안 이 창에는 팀 화면을 보여 준다 */
  const [popout, setPopout] = useState<Window | null>(null)
  const [popoutBlocked, setPopoutBlocked] = useState(false)
  /** 팝업 화면이 든 상자. 이 창 안(inlineHost)과 따로 띄운 창 사이를 통째로 옮긴다 (옮겨도 고르던 애드리브 · 보낸 기록이 그대로) */
  const [popupBox] = useState(() => {
    const el = document.createElement('div')
    el.style.display = 'contents'
    return el
  })
  const inlineHost = useRef<HTMLDivElement>(null)
  const popoutRef = useRef<Window | null>(null)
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

  useEffect(() => {
    if (state.connection === 'denied') settleCode(false)
  }, [state.connection])
  useEffect(() => {
    if (state.connection !== 'open') return
    const timer = setTimeout(() => settleCode(true), CODE_OK_MS)
    return () => clearTimeout(timer)
  }, [state.connection, typed])

  /** 손으로 넣은 코드도 주소의 코드처럼 이 창에만 두고, 연결된 뒤에 저장한다. 바로 저장하면 틀린 코드로 '연결'을 눌렀을 때
   *  저장해 둔 맞는 코드가 없어졌음 (QA 12/24) */
  const changeCode = (next: string) => {
    setTyped((n) => n + 1)
    try {
      sessionStorage.setItem(CODE_KEY, next)
    } catch {
      // 저장이 막혀 있어도 이번 접속에는 지장 없음
    }
    setCode(next)
    if (state.connection !== 'open') setAttempt((n) => n + 1)
  }

  // 이 창에 팀 화면을 보여 주는지 (팝업 화면을 따로 띄웠으면 항상)
  const showTeam = teamView || popout !== null
  // 팝업 · 시작 화면은 밝게, 팀 화면만 어둡게. 팀 화면 단축키는 팀 화면이 보일 때만
  const dark = show !== null && showTeam
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    teamShortcuts.on = dark
  }, [dark])

  /** 관객에게 나가는 것(임시 자막 · 대본 큐 · 화면 비우기)을 보내고 송출 번호를 돌려준다. 못 보냈으면 null: 연결이 끊겼거나,
   *  붙었지만 회차를 다시 잇는 중. 끊긴 동안 누른 것은 모아 두었다 나중에 보내지 않는다 (지난 자막이 한꺼번에 뜨면 안 됨).
   *  그 대신 화면이 보낸 것으로 표시하지 않고 못 보냈다고 알린다. 예전에는 안 나간 줄이 '송출됨'으로 보였음 (QA 12/23).
   *  보냈어도 관객에게 나갔는지는 엔진의 답으로 안다 (delivery.ts) */
  const sendOut = (msg: SubtitleSend | CueSend | ScreenClear, again?: number) => (state.connection === 'open' ? air(msg, again) : null)

  const sendSubtitle = (by: 'popup' | 'team') => (text: string, source: SubtitleSource, upTo?: number): number | null => {
    const n = sendOut({ type: 'subtitle.send', text, source })
    if (n === null) return null
    setSubtitles((list) => [...list, { n, at: Date.now(), text, source }])
    if (source !== 'recognized') return n
    const at = upTo ?? state.recognitionLog[state.recognitionLog.length - 1]?.at ?? Date.now()
    setAdlibConsumed((c) => ({ ...c, [by]: Math.max(c[by], at) }))
    return n
  }
  /** 안 나갔을 수 있는 임시 자막을 오퍼레이터가 다시 보냄 (두 화면 어디서든) */
  const resendSubtitle = (n: number) => {
    const s = subtitles.find((e) => e.n === n)
    if (s) sendOut({ type: 'subtitle.send', text: s.text, source: s.source }, n)
  }

  /** 음성인식 멈춤 / 다시 듣기. 브라우저 소리는 여기서 보내기를 멈추고, 서버 마이크 · 녹음은 엔진이 멈춘다 */
  const listen = (on: boolean) => {
    listeningRef.current = on
    setListening(on)
    capture.current?.setPaused(!on)
    send({ type: 'listen.set', on })
  }

  /** 따로 띄운 창을 닫는다. 창이 사라지기 전에 팝업 화면이 든 상자를 이 창으로 되돌린다 */
  const closePopout = useCallback(() => {
    inlineHost.current?.appendChild(popupBox)
    const w = popoutRef.current
    popoutRef.current = null
    if (w && !w.closed) w.close()
    setPopout(null)
  }, [popupBox])

  const start = (req: StartRequest) => {
    reset()
    setStartError(null)
    listeningRef.current = true
    setListening(true)
    setSendMode('manual')
    setTeamView(false)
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
      client_id: CLIENT_ID,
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
          if (!latest.current.refused) endShow(req.name)
          setShow(null)
          closePopout()
          setStartError(captureErrorMessage(e))
        })
    }
  }

  const end = () => {
    run.current++
    stopCapture()
    if (show && !notOurs(state) && state.connection !== 'taken') endShow(show.name) // 넘겨준 회차는 이어 받은 창의 것
    setShow(null)
    closePopout() // 따로 띄운 팝업 창도 닫는다
    reset() // 회차를 다시 잇는 중이었으면 그만둔다 (시작 화면의 연결 표시와 시작 버튼이 돌아오게)
    if (state.connection === 'taken') reconnect() // 넘겨준 연결은 닫힌 채라 다음 회차를 위해 새로 붙는다
  }

  // 팝업 화면을 작은 창으로 따로 띄우고 이 창에는 팀 화면을 (두 화면 같이 보기)
  const openPopout = () => {
    const w = openPopoutWindow()
    setPopoutBlocked(w === null)
    if (!w) return
    popoutRef.current = w
    setPopout(w)
    setTeamView(true)
  }
  // 팝업 화면이 든 상자를 보여 줄 곳에 둔다
  useLayoutEffect(() => {
    const target = popout ? popout.document.body : inlineHost.current
    if (target && popupBox.parentNode !== target) target.appendChild(popupBox)
  })

  // 따로 띄운 창을 사용자가 닫으면 되돌리고, 이 창을 닫거나 새로 고치면 그 창도 닫는다
  useEffect(() => {
    if (!popout) return
    popout.addEventListener('pagehide', closePopout)
    const timer = setInterval(() => {
      if (popout.closed) closePopout()
    }, 500)
    const closeWithMain = () => popout.close()
    window.addEventListener('pagehide', closeWithMain)
    return () => {
      popout.removeEventListener('pagehide', closePopout)
      clearInterval(timer)
      window.removeEventListener('pagehide', closeWithMain)
    }
  }, [popout, closePopout])

  // 회차를 못 열었거나 시간 제한으로 멈추거나 다른 연결이 회차를 넘겨받으면 소리 보내기도 멈춘다 (이어서 열지도 않음)
  const errorDuring = state.error?.during
  const taken = state.connection === 'taken'
  useEffect(() => {
    if (errorDuring === 'session.start' || errorDuring === 'limit' || taken) {
      stopCapture()
      resumable.current = false
    }
  }, [errorDuring, state.error?.at, taken])

  // 회차 중에 연결이 다시 열리면 같은 회차를 마지막 위치에서 이어서 연다. 배포본(Cloud Run --timeout 3600)은 WebSocket 을
  // 1시간에 끊고 서버는 끊길 때 회차를 닫아서, 예전에는 1시간 뒤 '엔진 응답이 늦어요'만 뜨고 추적이 멈췄음.
  // 화면 상태(인식 · 이탈 기록, 보낸 자막, 자동 넘기기)는 그대로 두고, 음성인식을 멈춰 뒀으면 다시 멈춘다
  // 마지막 위치는 실제로 들은 줄: 앞당긴 줄로 이어 열면 엔진이 그 줄을 확실한 위치로 답해서, 배우가 아직 안 한 줄이 자동으로 나간다
  const heardId = state.position ? heardLine(state.position).cueId : null
  const latest = useRef({ show, cueId: heardId, refused: notOurs(state) })
  useEffect(() => {
    latest.current = { show, cueId: heardId, refused: notOurs(state) }
  })
  const resume = useCallback(() => {
    const { show: s, cueId } = latest.current
    if (!s || !resumable.current) return
    const sent = send({
      type: 'session.start',
      show_id: s.name,
      cue_file: s.cueFile,
      cue_csv: s.csv,
      input: wireInput(s.input),
      resume: true,
      resume_cue_id: cueId,
      client_id: CLIENT_ID,
    })
    if (!sent) return
    resumed(Date.now())
    if (!listeningRef.current) send({ type: 'listen.set', on: false })
  }, [send, resumed])
  useEffect(() => {
    if (state.opens <= sessionOpens.current || !latest.current.show || !resumable.current) return
    sessionOpens.current = state.opens
    resume()
  }, [state.opens, resume])

  // 이어 열기가 '동시 회차'로 거절되면 3초 뒤 다시 보낸다. 와이파이가 순간 끊기면 엔진은 예전 연결이 끊긴 줄 30초쯤 모르고,
  // 같은 화면을 넘겨받지 못하는 예전 엔진은 그동안 '다른 사람이 쓰고 있습니다'로 거절한다. 예전에는 여기서 회차가 끝났음.
  // useEngine 이 60초까지 '다시 잇는 중'(rejoining)으로 두고, 그래도 못 열면 오류를 보여 준다
  const rejoinAt = state.rejoin?.at
  useEffect(() => {
    if (rejoinAt === undefined) return
    const timer = setTimeout(resume, REJOIN_EVERY_MS)
    return () => clearTimeout(timer)
  }, [rejoinAt, resume])

  // 회차 중에 새로 고침 · 창 닫기를 누르면 브라우저가 한 번 물어본다 (나가면 그 회차로 돌아올 수 없음)
  const inShow = show !== null
  useEffect(() => {
    if (!inShow) return
    const ask = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = true // 예전 브라우저
    }
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [inShow])

  // 화면을 닫을 때
  useEffect(() => stopCapture, [])

  if (!show) {
    return (
      <StartPanel connection={state.connection} code={code} onCode={changeCode} error={startError} onStart={start} />
    )
  }

  // 두 화면을 같이 켜 두고 보이는 쪽만 바꾼다 (display: contents 라서 감싼 div 가 배치에 끼지 않음).
  // 팝업 화면은 상자(popupBox) 안에 그리고, 상자를 이 창의 자리(inlineHost)나 따로 띄운 창에 둔다
  return (
    <>
      {createPortal(
        <PopupScreen
          showName={show.name}
          cues={show.cues}
          input={show.input}
          startedAt={show.startedAt}
          engine={state}
          listening={listening}
          onListen={listen}
          onSendSubtitle={sendSubtitle('popup')}
          onResend={resendSubtitle}
          onSay={(text) => send({ type: 'test.say', text })}
          onEnd={end}
          onTeamView={() => setTeamView(true)}
          autoSend={sendMode === 'auto'}
          autoHold={autoHold}
          onAuto={(on) => setSendMode(on ? 'auto' : 'manual')}
          adlibConsumedAt={adlibConsumed.team}
          poppedOut={popout !== null}
          popoutBlocked={popoutBlocked}
          onPopout={openPopout}
          onPopin={closePopout}
        />,
        popupBox,
      )}
      <div ref={inlineHost} style={{ display: showTeam ? 'none' : 'contents' }} />
      <div style={{ display: showTeam ? 'contents' : 'none' }}>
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
          onResend={resendSubtitle}
          onJump={(cueId) => send({ type: 'position.set', cue_id: cueId })}
          onSendCue={(cueId, auto) => sendOut({ type: 'cue.send', cue_id: cueId, auto })}
          onClearScreen={() => sendOut({ type: 'screen.clear' })}
          onDismissDeviation={(since) => send({ type: 'deviation.dismiss', since })}
          mode={sendMode}
          onMode={setSendMode}
          onAutoHold={setAutoHold}
          sent={subtitles}
          listening={listening}
          onListen={listen}
          adlibConsumedAt={adlibConsumed.popup}
          active={showTeam}
          poppedOut={popout !== null}
          popoutBlocked={popoutBlocked}
          onPopout={openPopout}
          onPopin={closePopout}
        />
      </div>
    </>
  )
}
