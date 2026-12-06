// 애드리브 카드. 대본에 없는 말이 들리면 뒤늦게(인식된 뒤) 뜨고, 오퍼레이터가 조금 고쳐서 송출한다 (12/3 피드백).
// - 한 번에 하나만 보여 준다. 송출하거나 '지우기'를 누르면 비우고, 다음 애드리브가 들리면 다시 뜬다 (예전에는 계속 쌓였음)
// - 송출하면 관객 화면에 원래 대사 아래 줄로 애드리브 대사가 함께 나간다 (오퍼레이터 화면에서만 파란색) (adlibText.ts)
// - 글자를 고치려고 누르면 맨 앞에 [ ] 를 넣고 그 안에 커서를 둔다. 인물 이름을 바로 쓰고, 비워 두면 보낼 때 지운다
// - 고치기 시작하면 새로 들린 말로 덮어쓰지 않고 아래에 따로 보여 준다 ('뒤에 붙이기')
// 여러 애드리브 후보 중 하나를 더블클릭해서 송출하는 기능은 엔진 쪽에서 후보를 보내면 이 카드에 붙인다.

import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { adlibSubtitle, cleanAdlib, NAME_SLOT } from '../adlibText'
import type { Cue } from '../cues'
import type { DeviationAlert, SubtitleSource } from '../protocol'
import { ADLIB_LINGER_MS } from '../settings'
import { mergeTranscripts } from '../transcripts'
import type { DeviationLogEntry, RecognitionEntry } from '../useEngine'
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
  /** subtitle = 관객 화면에 나갈 글자, adlib · anchorId = 오퍼레이터 화면에 파란색으로 표시할 것 */
  onSend: (subtitle: string, source: SubtitleSource, adlib: string, anchorId: number | null) => void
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
  const recognized = mergeTranscripts(heard.map((e) => e.transcript))
  const text = edited ?? recognized

  const open = manual || edited !== null || ((active || lingering) && recognized !== '')

  // 고친 뒤 새로 들린 말
  let incoming = ''
  if (edited !== null && frozenAt !== null) {
    const base = mergeTranscripts(heard.filter((e) => e.at <= frozenAt).map((e) => e.transcript))
    const later = heard.filter((e) => e.at > frozenAt)
    if (later.length > 0)
      incoming = recognized.startsWith(base) ? recognized.slice(base.length).trim() : mergeTranscripts(later.map((e) => e.transcript))
  }

  const lastHeardAt = () => heard[heard.length - 1]?.at ?? Date.now()

  // 처음 누를 때: 글자를 고정하고 맨 앞 [ ] 안에 커서
  const startEdit = () => {
    if (edited !== null) return
    const base = text.trimStart().startsWith('[') ? text : NAME_SLOT + text
    setEdited(base)
    setFrozenAt(lastHeardAt())
    caretToSlot.current = base.startsWith(NAME_SLOT)
  }

  const reset = () => {
    caretToSlot.current = false
    setManual(false)
    setEdited(null)
    setFrozenAt(null)
    setConsumedAt(recognitionLog[recognitionLog.length - 1]?.at ?? Date.now())
    setClosedSince(lastSince)
  }

  const send = () => {
    if (!cleanAdlib(text)) return
    const attach = withLine && anchor ? anchor : undefined
    onSend(adlibSubtitle(text, attach), manual ? 'manual' : 'recognized', cleanAdlib(text), attach?.id ?? null)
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

  return (
    <section className="pp-card pp-adlib" aria-label="애드리브">
      <header className="pp-adlib-head">
        <h2>{manual && recognized === '' ? '애드리브 직접 쓰기' : '애드리브가 들렸어요'}</h2>
        {active && <span className="pp-chip">듣는 중</span>}
      </header>

      <textarea
        ref={box}
        className="pp-adlib-text"
        value={text}
        onFocus={startEdit}
        onMouseUp={() => {
          if (caretToSlot.current) toSlot()
          caretToSlot.current = false
        }}
        onChange={(e) => setEdited(e.target.value)}
        onKeyDown={onKey}
        placeholder="[이름] 관객에게 보낼 말"
        rows={2}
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
          송출 <kbd>Enter</kbd>
        </button>
      </div>
    </section>
  )
}
