// 애드리브 카드. 대본에 없는 말이 들리면 뒤늦게(인식된 뒤) 뜨고, 오퍼레이터가 조금 고쳐서 송출한다 (12/3 피드백).
// - 한 번에 하나만 보여 준다. 송출하거나 '지우기'를 누르면 비우고, 다음 애드리브가 들리면 다시 뜬다 (예전에는 계속 쌓였음)
// - 송출하면 관객 화면에 원래 대사 아래 줄로 애드리브 대사가 함께 나간다 (오퍼레이터 화면에서만 파란색) (adlibText.ts)
// - 글자를 고치려고 누르면 맨 앞에 [ ] 를 넣고 그 안에 커서를 둔다. 인물 이름을 바로 쓰고, 비워 두면 보낼 때 지운다
// - 고치기 시작하면 새로 들린 말로 덮어쓰지 않고 아래에 따로 보여 준다 ('뒤에 붙이기')
// - 들린 말은 자막 한 줄 크기 후보로 나눠 보여 준다 (adlibPieces.ts). 두 번 누르면 그 후보만 바로 송출하고,
//   그 후보까지를 보낸 것으로 친다 (뒤 후보는 남음). 한 번 누르면 고르기: 송출 · 고치기가 그 후보만 대상으로

import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { adlibSubtitle, cleanAdlib, NAME_SLOT } from '../adlibText'
import type { Cue } from '../cues'
import type { DeviationAlert, SubtitleSource } from '../protocol'
import { ADLIB_LINGER_MS } from '../settings'
import type { DeviationLogEntry, RecognitionEntry } from '../useEngine'
import { adlibPieces, type AdlibPiece } from './adlibPieces'
import { AdlibLines } from './AdlibLines'

/** 복귀 알림과 같이 온 인식(돌아온 줄을 들은 조각)은 빼려고 복귀 시각보다 이만큼 앞에서 자른다 (AdlibPanel 과 같음) */
const RETURN_MSG_MARGIN_MS = 200

interface Props {
  /** 지금 애드리브 알림 (누락 · 반복 알림과 오퍼레이터가 닫은 것은 null) */
  deviation: DeviationAlert | null
  deviationLog: DeviationLogEntry[]
  recognitionLog: RecognitionEntry[]
  now: number
  /** 지금 대사 (애드리브가 시작될 때의 이 줄이 관객 화면에서 애드리브 위에 붙음) */
  currentId: number | null
  cueById: Map<number, Cue>
  /** subtitle = 관객 화면에 나갈 글자, adlib · anchorId = 오퍼레이터 화면에 파란색으로 표시할 것.
   *  upTo = 인식된 말을 이 받은 시각의 인식까지만 보냈음 (후보 하나만 보낸 때. 없으면 들린 말 전부) */
  onSend: (subtitle: string, source: SubtitleSource, adlib: string, anchorId: number | null, upTo?: number) => void
  /** 다른 화면(팀 화면)에서 인식된 애드리브를 송출한 때의 마지막 인식 시각. 그 전 인식은 이미 보낸 것으로 보고 뺀다 */
  consumedFloor?: number
}

export function AdlibCard({ deviation, deviationLog, recognitionLog, now, currentId, cueById, onSend, consumedFloor = 0 }: Props) {
  const [manual, setManual] = useState(false) // '직접 쓰기'로 열었음
  const [edited, setEdited] = useState<string | null>(null) // 고치기 시작하면 고정한 글자
  const [frozenAt, setFrozenAt] = useState<number | null>(null)
  const [consumedAt, setConsumedAt] = useState(0) // 송출 · 지우기 때 마지막 인식 시각. 그 뒤 인식만 다시 모은다
  const [lastSince, setLastSince] = useState<number | null>(null)
  const [closedSince, setClosedSince] = useState<number | null>(null)
  const [withLine, setWithLine] = useState(true)
  /** 애드리브가 붙을 원래 대사: 애드리브 알림이 처음 온 순간(또는 직접 쓰기를 연 순간)의 지금 대사 */
  const [anchorId, setAnchorId] = useState<number | null>(null)
  /** 후보만 보낸 곳: 모으는 구간 시작(from)이 같으면 이어 붙인 단어 중 앞에서 words 개는 보낸 것 */
  const [done, setDone] = useState<{ from: number; words: number } | null>(null)
  /** 한 번 눌러 고른 후보 (모으는 구간 시작과 첫 단어 번호). null 이면 들린 말 전부 */
  const [picked, setPicked] = useState<{ from: number; start: number } | null>(null)
  /** 고른 후보를 고치는 중이면 그 후보 (보내면 그 후보까지만 보낸 것으로). null 이면 전부 */
  const [editPiece, setEditPiece] = useState<AdlibPiece | null>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  const caretToSlot = useRef(false)

  const active = deviation !== null && deviation.return_cue_id === null
  if (active && deviation.since !== lastSince) {
    setLastSince(deviation.since)
    setAnchorId(currentId)
  }
  const anchor = anchorId !== null ? cueById.get(anchorId) : undefined

  // 글자를 고정한 뒤 커서를 [ ] 안으로. 마우스로 누르면 브라우저가 초점을 준 다음 누른 자리에 커서를 두므로
  // 마우스를 뗄 때 한 번 더 옮긴다. 글자를 치기 시작하면 그만둔다
  const toSlot = () => box.current?.setSelectionRange(1, 1)
  useLayoutEffect(() => {
    if (caretToSlot.current) toSlot()
  })

  const endedAt = active || lastSince === null ? null : (deviationLog.find((e) => e.since === lastSince)?.returnedAt ?? null)
  const lingering = endedAt !== null && closedSince !== lastSince && now - endedAt < ADLIB_LINGER_MS

  // 모으는 구간: 이탈 시작 ~ (복귀했으면) 복귀 직전. 송출 · 지우기 뒤에 들린 말만
  let from = Infinity
  let to = Infinity
  // 이탈이 이어지는 동안에는 송출 뒤에 새로 들린 말로 다시 뜬다 (배우가 애드리브를 이어 갈 때)
  if (!manual && lastSince !== null && (active || closedSince !== lastSince)) {
    from = lastSince
    if (endedAt !== null) to = endedAt - RETURN_MSG_MARGIN_MS
  }
  from = Math.max(from, consumedAt, consumedFloor)
  const heard = recognitionLog.filter((e) => e.at > from && e.at < to)
  const doneWords = done !== null && done.from === from ? done.words : 0
  const { words, at, pieces } = adlibPieces(heard, doneWords)
  const recognized = words.slice(doneWords).join(' ')
  const pick = picked !== null && picked.from === from ? pieces.find((p) => p.start === picked.start) : undefined
  const text = edited ?? pick?.text ?? recognized

  const open = manual || edited !== null || pick !== undefined || ((active || lingering) && recognized !== '')

  // 고친 뒤 새로 들린 말
  let incoming = ''
  if (edited !== null && frozenAt !== null)
    incoming = words.filter((_, i) => i >= doneWords && at[i] > frozenAt).join(' ')

  const lastHeardAt = () => heard[heard.length - 1]?.at ?? now

  // 처음 누를 때: 글자를 고정하고 맨 앞 [ ] 안에 커서
  const startEdit = () => {
    if (edited !== null) return
    const base = text.trimStart().startsWith('[') ? text : NAME_SLOT + text
    setEdited(base)
    setFrozenAt(lastHeardAt())
    setEditPiece(pick ?? null)
    caretToSlot.current = base.startsWith(NAME_SLOT)
  }

  const clearEdit = () => {
    caretToSlot.current = false
    setManual(false)
    setEdited(null)
    setFrozenAt(null)
    setEditPiece(null)
    setPicked(null)
  }

  // 지우기 · 전부 송출: 지금까지 들린 말을 모두 보낸 것으로
  const reset = () => {
    clearEdit()
    setConsumedAt(recognitionLog[recognitionLog.length - 1]?.at ?? now)
    setClosedSince(lastSince)
  }

  const emit = (adlib: string, source: SubtitleSource, upTo?: number) => {
    const attach = withLine && anchor ? anchor : undefined
    onSend(adlibSubtitle(adlib, attach), source, cleanAdlib(adlib), attach?.id ?? null, upTo)
  }

  // 후보 하나만 보냄: 그 후보까지를 보낸 것으로 치고 뒤 후보는 남긴다
  const sendPiece = (piece: AdlibPiece, adlib = piece.text) => {
    if (!cleanAdlib(adlib)) return
    emit(adlib, 'recognized', piece.until)
    clearEdit()
    setDone({ from, words: piece.end })
  }

  const send = () => {
    if (!cleanAdlib(text)) return
    const piece = edited !== null ? editPiece : (pick ?? null)
    if (piece && !manual) return sendPiece(piece, text)
    emit(text, manual ? 'manual' : 'recognized')
    reset()
  }

  // Enter 는 줄바꿈 대신 송출 (Shift+Enter 줄바꿈)
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    caretToSlot.current = false
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send()
    }
  }

  if (!open) {
    return (
      <section className="pp-card pp-adlib-idle" aria-label="애드리브">
        <p>애드리브가 들리면 여기에 나타나요</p>
        <button
          className="pp-ghost"
          onClick={() => {
            setManual(true)
            setAnchorId(currentId)
          }}
        >
          직접 쓰기
        </button>
      </section>
    )
  }

  const ready = cleanAdlib(text) !== ''
  // 후보 목록: 들린 말이 있으면. 고르는 동안 입력칸은 비워 두고 누르면 고른 후보(없으면 전부)로 채운다.
  // 고치는 동안에도 목록은 그대로 둔다 (누르지는 못함). 목록이 사라지면 입력칸이 위로 올라가 마우스를 떼는 곳이 바뀌어서
  // 커서가 [ ] 이름 칸으로 가지 않았음
  const listed = !manual && pieces.length > 0
  const choosing = listed && edited === null
  const typing = edited !== null || manual

  return (
    <section className="pp-card pp-adlib" aria-label="애드리브">
      <header className="pp-adlib-head">
        <h2>{manual && recognized === '' ? '애드리브 직접 쓰기' : '애드리브가 들렸어요'}</h2>
        {active && <span className="pp-chip">듣는 중</span>}
      </header>

      {listed && (
        <div className="pp-pieces-wrap">
          <span className="pp-hint">
            {choosing ? '두 번 누르면 바로 송출 · 한 번 누르면 고르기' : '고치는 중 (보내거나 지우면 다시 고를 수 있어요)'}
          </span>
          {/* 아래에서부터 쌓아서 후보가 많아도 새로 들린 것이 보이게 (column-reverse) */}
          <div className="pp-pieces" aria-label="들린 말 후보">
            {[...pieces].reverse().map((p) => (
              <button
                key={p.start}
                type="button"
                className={`pp-piece${p === pick ? ' picked' : ''}`}
                aria-pressed={p === pick}
                disabled={!choosing}
                title="두 번 누르면 바로 송출"
                onClick={() => setPicked(p === pick ? null : { from, start: p.start })}
                onDoubleClick={() => sendPiece(p)}
              >
                {p.text}
              </button>
            ))}
          </div>
        </div>
      )}

      <textarea
        ref={box}
        className="pp-adlib-text"
        value={choosing ? '' : text}
        onFocus={startEdit}
        onMouseUp={() => {
          if (caretToSlot.current) toSlot()
          caretToSlot.current = false
        }}
        onChange={(e) => setEdited(e.target.value)}
        onKeyDown={onKey}
        placeholder={choosing ? `누르면 ${pick ? '고른 말' : '들린 말'}을 고쳐서 보낼 수 있어요` : '[이름] 관객에게 보낼 말'}
        rows={choosing ? 1 : 2}
        autoFocus={manual}
      />
      {incoming && (
        <p className="pp-incoming">
          <span>새로 들린 말 · {incoming}</span>
          <button
            className="pp-link"
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              setEdited((prev) => [prev ?? '', incoming].map((s) => s.trim()).filter(Boolean).join(' '))
              setFrozenAt(lastHeardAt())
              setEditPiece(null) // 뒤에 붙였으면 보낼 때 들린 말 전부를 보낸 것으로
            }}
          >
            뒤에 붙이기
          </button>
        </p>
      )}

      <div className="pp-preview" aria-label="보낼 자막 미리보기">
        <span className="pp-preview-label">보낼 자막 (파란 줄이 애드리브)</span>
        <p>
          {ready ? (
            <AdlibLines anchor={withLine ? anchor : undefined} adlib={text} />
          ) : (
            <span className="pp-muted">보낼 말을 써 주세요</span>
          )}
        </p>
      </div>
      {anchor && (
        <label className="pp-check">
          <input type="checkbox" checked={withLine} onChange={(e) => setWithLine(e.target.checked)} />
          원래 대사 아래에 붙여서 보내기
        </label>
      )}

      <div className="pp-actions">
        <button className="pp-ghost" onClick={reset}>
          지우기
        </button>
        <button className="pp-send" onClick={send} disabled={!ready}>
          {choosing && !pick && pieces.length > 1 ? '전부 송출' : '송출'}
          {typing && <kbd>Enter</kbd>}
        </button>
      </div>
    </section>
  )
}
