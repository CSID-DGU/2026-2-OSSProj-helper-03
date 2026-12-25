// 시작 화면. 공연 이름 · 대본 파일 · 소리 입력만 받아 회차를 시작한다 (12/3 피드백으로 밝고 단순하게).
// 오퍼레이터는 오롯플래닛 송출 화면 옆에 이 화면을 작은 창으로 띄워 쓴다: '작은 창으로 열기'가 같은 주소를 작은 창으로 연다.
// 마이크 · 소리 재생은 버튼을 누른 그 창에서만 허락되므로, 회차 시작은 작은 창 안에서 누른다.
// 마지막으로 시작한 설정(공연 이름 · 큐 파일 내용 · 소리 입력)을 브라우저에 기억해 다음에 다시 채운다
// (회차를 끝내고 돌아올 때마다 샘플 대본으로 돌아가 다른 대본으로 시작하던 실수 방지).
// 인터넷 서버로 빌드하면(VITE_INPUTS, VITE_NEED_CODE) 브라우저 소리 입력과 접속 코드 칸이 보인다.

import { useState } from 'react'
import sampleCsv from '../mock/sample_cues.csv?raw'
import { decodeCueFile, parseCueFile, type Cue } from './cues'
import { AudienceQrButton } from './AudienceQr'
import { AVAILABLE_INPUTS, INPUT_LABEL, INPUT_OPTIONS, type InputChoice } from './inputs'
import { PracticeScreen } from './popup/PracticeScreen'
import { hasPracticed } from './popup/practiced'
import { ENGINE_URL, NEED_CODE, type Connection } from './useEngine'

const CONNECTION_LABEL: Record<Connection, string> = {
  connecting: '엔진 연결 중',
  open: '엔진 연결됨',
  closed: '엔진 연결 끊김 (다시 연결하는 중)',
  denied: '접속 코드가 맞지 않음',
  taken: '다른 창에서 회차를 이어 받음',
  rejoining: '회차를 다시 잇는 중',
}

/** 작은 창 크기 (오롯플래닛 송출 화면 옆에 둠) */
const POPUP_FEATURES = 'popup,width=380,height=620'
const POPUP_NAME = 'helper-popup'

/** 지금 창이 '작은 창으로 열기'로 연 창인지 */
const inPopup = () => window.name === POPUP_NAME

function openPopup(): boolean {
  const w = window.open(window.location.href, POPUP_NAME, POPUP_FEATURES)
  if (!w) return false
  w.focus()
  return true
}

// 오퍼레이터 기본은 마이크 (이 브라우저 마이크가 있으면 그것, 없으면 서버 마이크). 녹음 · 대사 입력은 시험용 설정에서
const DEFAULT_INPUT: InputChoice =
  (['browser-mic', 'mic'] as InputChoice[]).find((c) => AVAILABLE_INPUTS.includes(c)) ?? AVAILABLE_INPUTS[0]
const SAMPLE = { name: '샘플 공연', cueFile: 'sample_cues.csv', csv: sampleCsv, input: DEFAULT_INPUT }
const STORAGE_KEY = 'helper.start'

interface Saved {
  name: string
  cueFile: string
  csv: string
  input: InputChoice
}

const messageOf = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** 지난번 설정. 없거나 읽을 수 없으면(사생활 보호 모드 등) 샘플. 대본만 못 열면 error 에 까닭 (샘플로 조용히 바뀌지 않게) */
function loadSaved(): Saved & { error?: string } {
  let saved: Saved | null = null
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null') as Saved | null
  } catch {
    // 저장 안 됨 · 깨진 값: 샘플로 시작
  }
  if (!saved?.csv || !saved.cueFile) return SAMPLE
  const input = AVAILABLE_INPUTS.includes(saved.input) ? saved.input : DEFAULT_INPUT
  try {
    parseCueFile(saved.csv)
    return { ...saved, input }
  } catch (e) {
    return { ...SAMPLE, name: saved.name, input, error: `${saved.cueFile}: ${messageOf(e)}` }
  }
}

function save(value: Saved) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(value))
  } catch {
    // 저장이 막혀 있어도 회차 시작에는 지장 없음
  }
}

export interface StartRequest {
  name: string
  cueFile: string
  cues: Cue[]
  /** 큐 파일 내용 (CSV 또는 자막 JSON, 엔진에 그대로 보냄) */
  csv: string
  input: InputChoice
  /** '내 녹음 파일'로 고른 파일 */
  audioFile: File | null
}

interface Props {
  connection: Connection
  /** 지금 쓰는 접속 코드 */
  code: string
  onCode: (code: string) => void
  /** 회차를 못 열었을 때 (마이크 허용 안 됨 · 녹음 파일을 못 엶 등) */
  error: string | null
  onStart: (req: StartRequest) => void
}

export function StartPanel({ connection, code, onCode, error: startError, onStart }: Props) {
  const [initial] = useState(loadSaved)
  const [name, setName] = useState(initial.name)
  const [cueFile, setCueFile] = useState(initial.cueFile)
  const [csv, setCsv] = useState(initial.csv)
  const [cues, setCues] = useState<Cue[]>(() => parseCueFile(initial.csv))
  const [error, setError] = useState<string | null>(initial.error ?? null)
  const [input, setInput] = useState<InputChoice>(initial.input)
  const [audioFile, setAudioFile] = useState<File | null>(null)
  const [codeDraft, setCodeDraft] = useState(code)
  const [popupBlocked, setPopupBlocked] = useState(false)
  /** 1분 연습 중 (엔진 없이. 적어 둔 공연 이름 · 대본은 그대로) */
  const [practicing, setPracticing] = useState(false)

  const applyCsv = (fileName: string, text: string) => {
    setCues(parseCueFile(text))
    setCueFile(fileName)
    setCsv(text)
    setError(null)
  }

  const loadFile = async (file: File | undefined) => {
    if (!file) return
    try {
      applyCsv(file.name, decodeCueFile(new Uint8Array(await file.arrayBuffer())))
    } catch (e) {
      setError(`${file.name}: ${messageOf(e)}`)
    }
  }

  const start = () => {
    save({ name: name.trim(), cueFile, csv, input })
    onStart({ name: name.trim(), cueFile, cues, csv, input, audioFile })
  }

  if (practicing) return <PracticeScreen onDone={() => setPracticing(false)} />

  const options = INPUT_OPTIONS.filter((o) => AVAILABLE_INPUTS.includes(o.choice))
  const showCode = NEED_CODE || connection === 'denied'

  /** 시작 버튼이 꺼진 까닭 하나 (화면 위쪽 것부터). 시작할 수 있으면 null */
  const blocked =
    connection === 'denied'
      ? '접속 코드를 넣고 연결을 눌러 주세요'
      : connection !== 'open'
        ? '엔진에 연결되면 시작할 수 있어요'
        : name.trim() === ''
          ? '공연 이름을 적어 주세요'
          : error !== null // 틀린 파일을 고른 채 앞에 고른 대본으로 시작하지 않게
            ? '대본 파일을 다시 골라 주세요'
            : input === 'browser-file' && audioFile === null
              ? "아래 '시험용 설정'에서 녹음 파일을 골라 주세요"
              : null

  return (
    <main className="start">
      <header className="start-head">
        <h1>Helper</h1>
        <span className={`small conn conn-${connection}`} title={ENGINE_URL}>
          ● {connection === 'denied' && code === '' ? '접속 코드가 필요함' : CONNECTION_LABEL[connection]}
        </span>
      </header>
      <p className="muted">송출 프로그램 옆에 작게 띄워 두고 쓰세요.</p>

      {hasPracticed() ? (
        <button className="link small start-practice" onClick={() => setPracticing(true)}>
          1분 연습 다시 하기
        </button>
      ) : (
        <button className="secondary" onClick={() => setPracticing(true)}>
          처음이세요? 1분 연습해 보기
        </button>
      )}

      {!inPopup() && (
        <>
          <button className="secondary" onClick={() => setPopupBlocked(!openPopup())}>
            작은 창으로 열기
          </button>
          {popupBlocked && <p className="error small">팝업이 막혀 있습니다. 주소창 오른쪽에서 팝업을 허용해 주세요</p>}
        </>
      )}

      {showCode && (
        <form
          className="code-row"
          onSubmit={(e) => {
            e.preventDefault()
            onCode(codeDraft.trim())
          }}
        >
          <label>
            접속 코드
            <input value={codeDraft} onChange={(e) => setCodeDraft(e.target.value)} autoComplete="off" />
          </label>
          <button type="submit" className="small">
            연결
          </button>
        </form>
      )}
      {connection === 'denied' && code !== '' && (
        <p className="error small code-wrong" role="alert">
          접속 코드가 맞지 않아요. 다시 확인해 주세요
        </p>
      )}

      <label>
        공연 이름
        <input value={name} onChange={(e) => setName(e.target.value)} />
      </label>

      <label>
        대본 파일
        <input
          type="file"
          accept=".csv,text/csv,.json,application/json"
          // 비워 둬야 고쳐서 저장한 같은 파일을 다시 골랐을 때도 읽는다 (고른 대본 이름은 아래 줄에 나옴)
          onClick={(e) => (e.currentTarget.value = '')}
          onChange={(e) => loadFile(e.target.files?.[0])}
        />
      </label>
      <p className={`small ${error ? 'error' : 'muted'}`}>
        {error ?? `${cueFile} · ${cues.length}줄`}
        {(error || cueFile !== SAMPLE.cueFile) && (
          <button className="link small" onClick={() => applyCsv(SAMPLE.cueFile, SAMPLE.csv)}>
            샘플 대본으로
          </button>
        )}
      </p>

      {startError && <p className="error">{startError}</p>}

      <button
        className="start-go"
        disabled={blocked !== null}
        aria-describedby={blocked ? 'start-blocked' : undefined}
        onClick={start}
      >
        시작
      </button>
      {blocked && (
        <p id="start-blocked" className="muted small">
          {blocked}
        </p>
      )}

      {/* 팀 시험용: 소리 입력 고르기 · 관객 QR. 오퍼레이터는 열지 않아도 됨 */}
      <details className="start-more">
        <summary>시험용 설정 · 소리: {INPUT_LABEL[input]}</summary>
        <fieldset className="modes">
          {options.map((opt) => (
            <label key={opt.choice} className="mode">
              <input
                type="radio"
                name="input"
                value={opt.choice}
                checked={input === opt.choice}
                onChange={() => setInput(opt.choice)}
              />
              <span>
                {opt.label}
                <span className="muted small">{opt.hint}</span>
              </span>
            </label>
          ))}
          {input === 'browser-file' && (
            <label>
              녹음 파일
              <input type="file" accept="audio/*" onChange={(e) => setAudioFile(e.target.files?.[0] ?? null)} />
            </label>
          )}
          {(input === 'browser-mic' || input === 'browser-file') && (
            <p className="muted small">소리는 저장하지 않고, 음성인식(Google)에만 보냅니다.</p>
          )}
        </fieldset>
        <div className="muted small">
          관객 휴대폰 자막 QR <AudienceQrButton className="link small" />
        </div>
      </details>
    </main>
  )
}
