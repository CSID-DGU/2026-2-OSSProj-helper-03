// 애드리브 카드. 대본에 없는 말이 들리면 뒤늦게(인식된 뒤) 뜨고, 오퍼레이터가 조금 고쳐서 송출한다 (12/3 피드백).
// - 한 번에 하나만 보여 준다. 송출하거나 '지우기'를 누르면 비우고, 다음 애드리브가 들리면 다시 뜬다 (예전에는 계속 쌓였음)
// - 고르거나 고치는 중에는 그 후보를 붙잡아 둔다: 복귀 알림 · 새 인식 · 새 애드리브 알림이 와도 고르던 것은 그대로 (12/10)
// - 송출하면 관객 화면에 원래 대사 아래 줄로 애드리브 대사가 함께 나간다 (오퍼레이터 화면에서만 파란색) (adlibText.ts)
// - 들린 말은 자막 한 줄 크기 후보로 나눠 보여 준다 (adlibPieces.ts). 두 번 누르면 그 후보만 바로 송출하고,
//   그 후보까지를 보낸 것으로 친다 (뒤 후보는 남음)
// - 한 번 누르면 고르기, 다시 누르면 그것만 풀기. 여러 개를 같이 고를 수 있다 (12/8 팀 요청)
// - 고른 후보마다 아래에 입력칸이 하나씩 생겨 따로 고친다. 고친 내용은 후보별로 남아서 다른 후보를 고르거나 풀어도
//   그대로다. 고치는 중에도 목록에서 고르고 풀 수 있다
// - 입력칸을 처음 누르면 맨 앞에 [ ] 를 넣고 그 안에 커서를 둔다. 인물 이름을 바로 쓰고, 비워 두면 보낼 때 지운다
// - 송출: 고른 후보들을 원래 대사 아래에 한 줄씩. 안 골랐으면 들린 후보 전부. 보낸 후보 가운데 가장 뒤까지를 보낸 것으로 친다
// - 연결이 끊겨 못 보냈으면 고른 것 · 쓴 글을 그대로 두고 '송출되지 않았어요'를 보여 준다 (예전에는 보낸 것처럼 비웠음)
// - 못 보낸 글이 남아 있는 동안 새로 들린 애드리브는 '들린 말 보기'로 오가며 볼 수 있다. 글을 보내거나 지워도 후보는 남는다

import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { adlibSubtitle, cleanAdlib, NAME_SLOT } from '../adlibText'
import type { Cue } from '../cues'
import type { DeviationAlert, SubtitleSource } from '../protocol'
import { ADLIB_LINGER_MS } from '../settings'
import { heardFrom, type DeviationLogEntry, type RecognitionEntry } from '../useEngine'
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
  /** 지금 애드리브가 붙을 원래 대사: 마지막으로 확실했던 줄. 화면의 지금 줄이 불확실하면 그 줄은 배우가 아직 안 한 대사일 수 있어서
   *  쓰지 않는다 (안 한 대사가 애드리브와 함께 먼저 나갔음, QA 12/23) */
  anchorCueId: number | null
  cueById: Map<number, Cue>
  /** subtitle = 관객 화면에 나갈 글자, adlib · anchorId = 오퍼레이터 화면에 파란색으로 표시할 것.
   *  upTo = 인식된 말을 이 받은 시각의 인식까지만 보냈음 (후보 하나만 보낸 때. 없으면 들린 말 전부).
   *  연결이 끊겨 못 보냈으면 false */
  onSend: (subtitle: string, source: SubtitleSource, adlib: string, anchorId: number | null, upTo?: number) => boolean
  /** 다른 화면(팀 화면)에서 인식된 애드리브를 송출한 때의 마지막 인식 시각. 그 전 인식은 이미 보낸 것으로 보고 뺀다 */
  consumedFloor?: number
  /** '지우기'를 눌렀을 때 (연습 화면이 다음 단계로 가려고) */
  onClear?: () => void
}

export function AdlibCard({ deviation, deviationLog, recognitionLog, now, anchorCueId, cueById, onSend, consumedFloor = 0, onClear }: Props) {
  const [manual, setManual] = useState(false) // '직접 쓰기'로 열었음
  const [typed, setTyped] = useState('') // 직접 쓰기 글자
  /** 연결이 끊겨 못 보낸 직접 쓰기 글: 처음 못 보낸 때의 마지막 인식 시각(그 뒤에 들린 말은 새 애드리브로 본다)과 그 글이 붙을 원래 대사.
   *  예전에는 이 글이 남아 있으면 그동안 들린 후보가 안 보이고, 글을 보내면 후보도 보낸 것으로 쳤음 (QA 12/24) */
  const [left, setLeft] = useState<{ at: number; anchorId: number | null } | null>(null)
  const [peek, setPeek] = useState(false) // 못 보낸 글을 두고 들린 말을 보는 중
  const [consumedAt, setConsumedAt] = useState(0) // 전부 송출 · 지우기 때 마지막 인식 시각. 그 뒤 인식만 다시 모은다
  /** 이 카드가 모으고 있는 애드리브 (그 알림의 since) */
  const [lastSince, setLastSince] = useState<number | null>(null)
  const [withLine, setWithLine] = useState(true)
  /** 애드리브가 붙을 원래 대사: 애드리브 알림이 처음 온 순간(또는 직접 쓰기를 연 순간)의 anchorCueId */
  const [anchorId, setAnchorId] = useState<number | null>(null)
  /** 후보만 보낸 곳: 모으는 구간 시작(from)이 같으면 이어 붙인 단어 중 앞에서 words 개는 보낸 것 */
  const [done, setDone] = useState<{ from: number; words: number } | null>(null)
  /** 고른 후보들 (모으는 구간 시작과 첫 단어 번호들) */
  const [sel, setSel] = useState<{ from: number; starts: number[] }>({ from: NaN, starts: [] })
  /** 후보별로 고친 글자 (모으는 구간 시작과 첫 단어 번호 → 글자). 고르거나 풀어도 남는다 */
  const [edits, setEdits] = useState<{ from: number; map: Record<number, string> }>({ from: NaN, map: {} })
  const inputs = useRef(new Map<number, HTMLInputElement>())
  const manualBox = useRef<HTMLTextAreaElement>(null)
  // 후보를 고르기 · 고치기 시작할 때 보던 인식 목록 (아래 busy 설명)
  const [held, setHeld] = useState<{ from: number; heard: Props['recognitionLog'] } | null>(null)
  /** 방금 누른 송출이 연결이 끊겨 나가지 않았음: 그때 열려 있던 카드 (다음 송출이 나가거나 지우면 내림. 다음 애드리브에는 안 보임) */
  const [unsentIn, setUnsentIn] = useState<string | null>(null)
  // 커서를 [ ] 안으로: 다음 그리기 뒤 한 번 (slotNext), 마우스로 눌렀으면 뗄 때 한 번 더 (slotMouse). 글자를 치면 그만둔다
  // (계속 옮기면 한글을 칠 때마다 커서가 앞으로 돌아가 '민수'가 '수민'으로 들어갔음)
  const slotNext = useRef<number | 'manual' | null>(null)
  const slotMouse = useRef<number | 'manual' | null>(null)
  const boxOf = (key: number | 'manual') => (key === 'manual' ? manualBox.current : inputs.current.get(key))
  const toSlot = (key: number | 'manual' | null) => {
    if (key !== null) boxOf(key)?.setSelectionRange(1, 1)
  }
  const stopSlot = () => {
    slotNext.current = null
    slotMouse.current = null
  }

  const active = deviation !== null && deviation.return_cue_id === null
  /** 지금 알림이 이 카드가 모으고 있는 그 애드리브인지 (고르던 중에 새 애드리브 알림이 오면 아님) */
  const tracking = active && deviation.since === lastSince
  // 입력칸을 처음 누르면 맨 앞 [ ] 안으로 커서. 마우스로 누르면 브라우저가 누른 자리에 커서를 두므로 뗄 때 한 번 더
  useLayoutEffect(() => {
    if (slotNext.current === null) return
    toSlot(slotNext.current)
    slotMouse.current = slotNext.current
    slotNext.current = null
  })

  const endedAt = tracking || lastSince === null ? null : (deviationLog.find((e) => e.since === lastSince)?.returnedAt ?? null)
  const lingering = endedAt !== null && now - endedAt < ADLIB_LINGER_MS

  // 모으는 구간: 이탈 시작 ~ (복귀했으면) 복귀 직전. 송출 · 지우기 뒤에 들린 말만 (consumedAt).
  // 예전에는 한 애드리브 안에서 '전부 송출' · '지우기'를 한 번 누르면 그 애드리브는 닫은 것으로 쳐서, 그 뒤에 들린
  // 후보를 고르던 중에 복귀 알림이 오면 카드가 통째로 닫혔음 (12/10). 이제 보낸 곳(consumedAt)만 기억한다
  let from = Infinity
  let to = Infinity
  if ((!manual || left) && lastSince !== null) {
    from = heardFrom(deviationLog, lastSince)
    if (endedAt !== null) to = endedAt - RETURN_MSG_MARGIN_MS
  }
  from = Math.max(from, consumedAt, consumedFloor, left?.at ?? 0)
  const heardNow = recognitionLog.filter((e) => e.at > from && e.at < to)
  // 후보를 고르거나 고치는 중이면 그때 보던 후보는 그대로 붙잡아 둔다. 복귀 알림으로 모으는 구간이 바뀌거나 새 인식이
  // 들어오면 후보가 다시 나뉘어, 고르던 후보 · 고친 글자가 엉뚱한 후보에 붙거나 사라졌음 (12/9 시연 녹화).
  // 그 뒤에 새로 들린 말은 붙잡아 둔 후보 뒤에 새 후보로 이어 붙인다
  const busy =
    (sel.from === from && sel.starts.length > 0) || (edits.from === from && Object.keys(edits.map).length > 0)
  const holding = busy && held !== null && held.from === from
  const heard = holding ? held.heard : heardNow
  const hold = () => {
    if (!busy) setHeld({ from, heard })
  }

  // 새 애드리브 알림: 고르거나 고치는 중이 아니면 그 애드리브로 넘어간다. 고르는 중이면 지금 것을 보내거나 지울 때까지
  // 기다린다 (예전에는 바로 넘어가서, 복귀 뒤 다음 알림이 뜨는 순간 고르던 후보와 입력칸이 사라졌음)
  const waiting = active && !tracking && busy
  if (active && !tracking && !busy) {
    setLastSince(deviation.since)
    setAnchorId(anchorCueId)
  }

  const doneWords = done !== null && done.from === from ? done.words : 0
  const kept = adlibPieces(heard, doneWords)
  // 붙잡아 둔 뒤에 새로 들린 말 (이 애드리브가 이어지는 중이거나 복귀로 끝났을 때만. 알림을 닫아서 복귀가 없으면 대본 대사가 섞임)
  const later = holding && (tracking || endedAt !== null) ? adlibPieces(heardNow, Math.max(kept.words.length, doneWords)).pieces : []
  const pieces = [...kept.pieces, ...later]
  const editMap = edits.from === from ? edits.map : {}
  const textOf = (p: AdlibPiece) => editMap[p.start] ?? p.text
  const picked = pieces.filter((p) => sel.from === from && sel.starts.includes(p.start))
  const edited = pieces.some((p) => editMap[p.start] !== undefined)

  const heardAny = picked.length > 0 || edited || ((tracking || lingering) && pieces.length > 0)
  const open = manual || heardAny
  if (peek && !heardAny) setPeek(false) // 볼 후보가 없어지면 쓴 글로. 그 뒤 새로 들려도 글을 고치는 중에 화면이 바뀌지 않게
  /** 직접 쓰기 칸을 보여 주는지 (못 보낸 글이 있으면 후보가 있을 때만 후보로 바꿔 볼 수 있음) */
  const writing = manual && !(peek && heardAny)
  const thisCard = writing ? 'manual' : `${lastSince}`
  const lineId = writing && left ? left.anchorId : anchorId
  const anchor = lineId !== null ? cueById.get(lineId) : undefined

  const linesOf = (list: AdlibPiece[]) => list.map((p) => cleanAdlib(textOf(p))).filter(Boolean)
  const outgoing = writing ? [cleanAdlib(typed)].filter(Boolean) : linesOf(picked.length > 0 ? picked : pieces)
  const ready = outgoing.length > 0

  const toggle = (p: AdlibPiece) => {
    hold()
    const starts = sel.from === from ? sel.starts : []
    setSel({ from, starts: starts.includes(p.start) ? starts.filter((s) => s !== p.start) : [...starts, p.start] })
  }

  const setEdit = (start: number, value: string) => {
    hold()
    setEdits({ from, map: { ...editMap, [start]: value } })
  }

  /** 직접 쓴 글을 비운다 (들린 후보는 그대로) */
  const dropTyped = () => {
    stopSlot()
    setManual(false)
    setTyped('')
    setLeft(null)
    setPeek(false)
    setUnsentIn(null)
    if (left) setConsumedAt((at) => Math.max(at, left.at))
  }

  const clearAll = () => {
    stopSlot()
    if (!left) {
      setManual(false)
      setTyped('')
    }
    setSel({ from: NaN, starts: [] })
    setEdits({ from: NaN, map: {} })
    setUnsentIn(null)
  }

  // 지우기 · 전부 송출: 지금까지 들린 말을 모두 보낸 것으로 (못 보낸 글은 따로 남는다)
  const reset = () => {
    clearAll()
    setConsumedAt(recognitionLog[recognitionLog.length - 1]?.at ?? now)
  }

  const emit = (lines: string[], source: SubtitleSource, upTo?: number): boolean => {
    const adlib = lines.join('\n')
    const attach = withLine && anchor ? anchor : undefined
    const ok = onSend(adlibSubtitle(adlib, attach), source, adlib, attach?.id ?? null, upTo)
    setUnsentIn(ok ? null : thisCard)
    return ok
  }

  // 후보 몇 개만 보냄: 보낸 것 가운데 가장 뒤 후보까지를 보낸 것으로 치고, 그 뒤 후보 · 고른 것 · 고친 글자는 남긴다
  const sendPieces = (list: AdlibPiece[]) => {
    const lines = linesOf(list)
    if (lines.length === 0) return
    const last = list.reduce((a, b) => (b.end > a.end ? b : a))
    if (!emit(lines, 'recognized', last.until)) return // 못 보냄: 후보 · 고른 것 · 고친 글자를 그대로 둔다
    stopSlot()
    setDone({ from, words: last.end })
    // 보낸 후보는 고른 것 · 고친 글자에서 뺀다 (남은 게 없으면 후보 목록을 다시 새 인식에 맞춤)
    const sent = new Set(list.map((p) => p.start))
    if (sel.from === from) setSel({ from, starts: sel.starts.filter((s) => !sent.has(s)) })
    if (edits.from === from) {
      setEdits({ from, map: Object.fromEntries(Object.entries(edits.map).filter(([s]) => !sent.has(Number(s)))) })
    }
  }

  const send = () => {
    if (!ready) return
    if (writing) {
      if (!emit(outgoing, 'manual')) setLeft((l) => l ?? { at: recognitionLog[recognitionLog.length - 1]?.at ?? now, anchorId })
      else if (left) dropTyped()
      else reset()
    } else if (picked.length > 0) {
      sendPieces(picked)
    } else if (emit(outgoing, 'recognized')) {
      reset()
    }
  }

  // Enter 는 송출 (입력칸), Shift+Enter 줄바꿈 (직접 쓰기)
  const onEnter = (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    stopSlot()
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
            setTyped(NAME_SLOT)
            slotNext.current = 'manual'
            setAnchorId(anchorCueId)
          }}
        >
          직접 쓰기
        </button>
      </section>
    )
  }

  const listed = !writing && pieces.length > 0

  return (
    <section className="pp-card pp-adlib" aria-label="애드리브">
      <header className="pp-adlib-head">
        <h2>{writing ? '애드리브 직접 쓰기' : '애드리브가 들렸어요'}</h2>
        {tracking && <span className="pp-chip">듣는 중</span>}
      </header>
      {waiting && <p className="pp-hint pp-waiting">새 애드리브가 또 들렸어요. 지금 고른 것을 보내거나 지우면 나타나요</p>}
      {left && heardAny && (
        <p className="pp-hint pp-waiting pp-left">
          {writing ? '그사이 애드리브가 또 들렸어요' : '못 보낸 글이 남아 있어요'}
          <button className="pp-link" onClick={() => setPeek(writing)}>
            {writing ? '들린 말 보기' : '쓴 글 보기'}
          </button>
        </p>
      )}

      {listed && (
        <div className="pp-pieces-wrap">
          <span className="pp-hint">누르면 고르기 (여러 개), 다시 누르면 풀기 · 두 번 누르면 바로 송출</span>
          {/* 아래에서부터 쌓아서 후보가 많아도 새로 들린 것이 보이게 (column-reverse) */}
          <div className="pp-pieces" aria-label="들린 말 후보">
            {[...pieces].reverse().map((p) => {
              const on = picked.includes(p)
              const changed = editMap[p.start] !== undefined
              return (
                <button
                  key={p.start}
                  type="button"
                  className={`pp-piece${on ? ' picked' : ''}`}
                  aria-pressed={on}
                  title="두 번 누르면 바로 송출"
                  onClick={() => toggle(p)}
                  onDoubleClick={() => sendPieces([p])}
                >
                  {cleanAdlib(textOf(p)) || p.text}
                  {changed && <span className="pp-piece-edited">고침</span>}
                </button>
              )
            })}
          </div>
        </div>
      )}

      {listed && picked.length > 0 && (
        <div className="pp-edits" aria-label="고른 말 고치기">
          <span className="pp-hint">고른 말 고치기 (입력칸을 누르면 맨 앞 [ ] 에 이름)</span>
          {picked.map((p) => (
            <input
              key={p.start}
              ref={(el) => {
                if (el) inputs.current.set(p.start, el)
                else inputs.current.delete(p.start)
              }}
              className="pp-adlib-text pp-piece-input"
              value={textOf(p)}
              onFocus={() => {
                if (editMap[p.start] !== undefined) return
                setEdit(p.start, p.text.trimStart().startsWith('[') ? p.text : NAME_SLOT + p.text)
                slotNext.current = p.start
              }}
              onMouseDown={(e) => {
                // 떼는 곳은 입력칸 밖일 수 있어서 문서에서 듣는다: 긴 후보는 누르는 순간 목록에 [ ] · '고침'이 붙어 두 줄이 되고
                // 입력칸이 아래로 밀려, 이름이 누른 자리(문장 가운데)에 들어갔음 (12/16)
                e.currentTarget.ownerDocument.addEventListener(
                  'mouseup',
                  () => {
                    if (slotMouse.current === p.start) toSlot(p.start)
                    slotMouse.current = null
                  },
                  { once: true },
                )
              }}
              onChange={(e) => {
                stopSlot()
                setEdit(p.start, e.target.value)
              }}
              onKeyDown={onEnter}
            />
          ))}
        </div>
      )}

      {writing && (
        <textarea
          ref={manualBox}
          className="pp-adlib-text"
          value={typed}
          onMouseUp={() => {
            if (slotMouse.current === 'manual') toSlot('manual')
            slotMouse.current = null
          }}
          onChange={(e) => {
            stopSlot()
            setTyped(e.target.value)
          }}
          onKeyDown={onEnter}
          placeholder="[이름] 관객에게 보낼 말"
          rows={2}
          autoFocus
        />
      )}

      <div className="pp-preview" aria-label="보낼 자막 미리보기">
        <span className="pp-preview-label">보낼 자막 (파란 줄이 애드리브)</span>
        <p>
          {ready ? (
            <AdlibLines anchor={withLine ? anchor : undefined} adlib={outgoing.join('\n')} />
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

      {(writing && left ? true : unsentIn === thisCard) && (
        <p className="pp-unsent" role="alert">
          연결이 끊겨 송출되지 않았어요. 다시 연결되면 한 번 더 보내 주세요
        </p>
      )}

      <div className="pp-actions">
        <button
          className="pp-ghost"
          onClick={() => {
            if (writing && left) dropTyped()
            else reset()
            onClear?.()
          }}
        >
          지우기
        </button>
        <button className="pp-send" onClick={send} disabled={!ready}>
          {writing ? '송출' : picked.length > 0 ? `고른 ${picked.length}줄 송출` : pieces.length > 1 ? '전부 송출' : '송출'}
          <kbd>Enter</kbd>
        </button>
      </div>
    </section>
  )
}
