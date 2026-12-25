// 애드리브 임시 자막. 대본을 벗어났을 때 오퍼레이터가 자막을 바로 만들어 송출한다.
//  ① 인식된 말: 이탈 뒤 들린 말을 모아 보여 주고, 고쳐서 송출할 수 있다
//  ② 직접 작성: 오퍼레이터가 처음부터 써서 송출
// 이탈 중에 자동으로 열린다. 대본으로 돌아온 뒤에도 ADLIB_LINGER_MS 동안, 그리고 입력창을 누르고 있거나 쓰던 내용이
// 있으면 닫히지 않는다 (짧은 애드리브는 알림이 뜨자마자 복귀해서 칸이 바로 닫혔음). 송출 판단은 오퍼레이터가 한다.
//
// ①을 누르면 그때 글자를 고정하고 자동 갱신을 멈춘다 (예전에는 고치기 전까지 새 인식이 올 때마다 글자를 다시 채워서
// 커서가 끝으로 튀거나 사라졌음). 그 뒤 새로 들린 말은 아래에 따로 보여 주고 '뒤에 붙이기'로 넣는다.
// 누르기만 하고 안 고친 채 나가면 다시 자동으로 채운다.
// 복귀한 뒤의 ①은 이탈 시작 ~ 복귀 사이에 들린 말만 모은다 (돌아온 다음 줄 대사는 넣지 않음).

import { useState, type FocusEvent, type KeyboardEvent } from 'react'
import { DELIVERY_TAG, isOut, type Delivery } from '../delivery'
import type { SubtitleSource } from '../protocol'
import { ADLIB_LINGER_MS } from '../settings'
import { mergeTranscripts } from '../transcripts'
import { heardFrom, type DeviationLogEntry, type RecognitionEntry } from '../useEngine'

/** 직접 열었을 때 몇 초 전 인식부터 채울지 */
const MANUAL_LOOKBACK_MS = 10_000
/** 복귀 알림과 같이 온 인식(돌아온 줄을 들은 조각)은 빼려고, 복귀 알림을 받은 시각보다 이만큼 앞에서 자른다.
 *  엔진은 한 인식 결과의 위치 갱신과 복귀 알림을 바로 이어서 보낸다 (engine/pipeline.py _handle) */
const RETURN_MSG_MARGIN_MS = 200

export interface SentSubtitle {
  /** 송출 번호 (나갔는지는 delivery.ts 로 봄) */
  n: number
  at: number
  text: string
  source: SubtitleSource
}

interface Props {
  /** 지금 이탈 중이면 그 시작 시각, 아니면 null */
  deviationSince: number | null
  /** 이탈 기록 (복귀 시각을 찾는 데 씀) */
  deviationLog: DeviationLogEntry[]
  recognitionLog: RecognitionEntry[]
  sent: SentSubtitle[]
  deliveryOf: (n: number) => Delivery
  /** 안 나갔을 수 있는 것을 다시 보내기. 연결이 끊겨 있으면 없음 */
  onResend?: (n: number) => void
  now: number
  /** 다른 화면(팝업)에서 인식된 애드리브를 송출한 때의 마지막 인식 시각. 그 전 인식은 이미 보낸 것으로 보고 뺀다 */
  consumedFloor?: number
  /** 연결이 끊겨 못 보냈으면 false (쓴 글을 그대로 둔다) */
  onSend: (text: string, source: SubtitleSource) => boolean
}

const clock = (ms: number) =>
  new Date(ms).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

const SOURCE_LABEL: Record<SubtitleSource, string> = { recognized: '인식 수정', manual: '직접 작성' }

export function AdlibPanel({ deviationSince, deviationLog, recognitionLog, sent, deliveryOf, onResend, now, consumedFloor = 0, onSend }: Props) {
  const [openedAt, setOpenedAt] = useState<number | null>(null) // 직접 연 시각
  const [edited, setEdited] = useState<string | null>(null) // ①을 누르거나 고치면 고정한 글자
  const [frozenAt, setFrozenAt] = useState<number | null>(null) // ①을 고정할 때 들어 있던 마지막 인식의 받은 시각
  const [focusText, setFocusText] = useState<string | null>(null) // 누르기만 하고 안 고쳤으면 그때 글자 (나가면 자동으로 되돌림)
  const [manual, setManual] = useState('')
  const [focused, setFocused] = useState(false) // 칸 안 입력창 · 버튼을 누르고 있음
  const [consumedAt, setConsumedAt] = useState(0) // ①을 송출할 때 마지막 인식 시각. 그 뒤 인식만 다시 모은다
  // 가장 최근 이탈 시작 시각. 복귀한 뒤에도 쓰던 내용을 이어 고칠 수 있게 기억한다
  const [lastSince, setLastSince] = useState<number | null>(null)
  const [closedSince, setClosedSince] = useState<number | null>(null) // 복귀 뒤 '닫기'를 누른 이탈 (더 머무르지 않음)
  if (deviationSince !== null && deviationSince !== lastSince) setLastSince(deviationSince)

  const active = deviationSince !== null
  // 복귀 시각 (화면이 복귀 알림을 받은 시각). 오퍼레이터가 잘못된 알림으로 닫은 이탈은 복귀가 없어서 머무르지 않음
  const endedAt = active || lastSince === null ? null : (deviationLog.find((e) => e.since === lastSince)?.returnedAt ?? null)
  const lingering = endedAt !== null && closedSince !== lastSince && now - endedAt < ADLIB_LINGER_MS
  const visible = active || lingering || focused || openedAt !== null || edited !== null || manual.trim() !== ''

  if (!visible) {
    return (
      <section className="panel adlib adlib-closed">
        <h2>애드리브 임시 자막</h2>
        <button className="ghost small" onClick={() => setOpenedAt(Date.now())}>
          열기
        </button>
      </section>
    )
  }

  // 모으는 구간: 이탈 중이면 이탈 시작부터, 직접 열었으면 연 시각 조금 전부터, 복귀한 뒤면 이탈 시작 ~ 복귀
  let from = Infinity
  let to = Infinity
  if (deviationSince !== null) from = heardFrom(deviationLog, deviationSince)
  else if (openedAt !== null) from = openedAt - MANUAL_LOOKBACK_MS
  else if (lastSince !== null) {
    from = heardFrom(deviationLog, lastSince)
    if (endedAt !== null) to = endedAt - RETURN_MSG_MARGIN_MS
  }
  from = Math.max(from, consumedAt, consumedFloor)
  const heard = recognitionLog.filter((e) => e.at > from && e.at < to)
  const recognized = mergeTranscripts(heard.map((e) => e.transcript))
  const text1 = edited ?? recognized

  // ①을 고정한 뒤 새로 들린 말: 고정할 때 글자 뒤에 이어진 부분만 (겹쳐 보낸 조각이라 앞부분은 이미 들어 있음)
  let incoming = ''
  if (edited !== null && frozenAt !== null) {
    const base = mergeTranscripts(heard.filter((e) => e.at <= frozenAt).map((e) => e.transcript))
    const later = heard.filter((e) => e.at > frozenAt)
    if (later.length > 0) {
      incoming = recognized.startsWith(base)
        ? recognized.slice(base.length).trim()
        : mergeTranscripts(later.map((e) => e.transcript))
    }
  }

  const lastHeardAt = () => heard[heard.length - 1]?.at ?? Date.now()

  const freeze = () => {
    if (edited !== null) return
    setEdited(text1)
    setFocusText(text1)
    setFrozenAt(lastHeardAt())
  }

  const unfreeze = () => {
    setEdited(null)
    setFocusText(null)
    setFrozenAt(null)
  }

  const appendIncoming = () => {
    if (!incoming) return
    setEdited((prev) => [prev ?? '', incoming].map((s) => s.trim()).filter(Boolean).join(' '))
    setFocusText(null)
    setFrozenAt(lastHeardAt())
  }

  const send = (text: string, source: SubtitleSource) => {
    const line = text.trim()
    if (!line) return
    if (!onSend(line, source)) return
    if (source === 'recognized') {
      unfreeze()
      setConsumedAt(recognitionLog[recognitionLog.length - 1]?.at ?? 0)
    } else {
      setManual('')
    }
  }

  // 실수로 송출하지 않게 Enter는 줄바꿈, Ctrl+Enter 로 송출
  const onKey = (source: SubtitleSource, text: string) => (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      send(text, source)
    }
  }

  const close = () => {
    setOpenedAt(null)
    unfreeze()
    setManual('')
    setFocused(false)
    setClosedSince(lastSince)
  }

  // 칸 밖으로 나갈 때만 (칸 안의 다른 입력창 · 버튼으로 옮기는 것은 그대로)
  const onSectionBlur = (e: FocusEvent<HTMLElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setFocused(false)
  }

  const status =
    edited === null
      ? lingering
        ? '이탈 동안 들린 말'
        : '자동으로 채워지는 중'
      : focusText !== null
        ? '고정됨 · 새로 들린 말은 아래에'
        : '수정 중 · 자동 갱신 멈춤'

  return (
    <section
      className="panel adlib"
      aria-label="애드리브 임시 자막"
      onFocus={() => setFocused(true)}
      onBlur={onSectionBlur}
    >
      <header className="adlib-head">
        <h2>
          애드리브 임시 자막 {active && <span className="adlib-live">이탈 중</span>}
          {!active && lingering && <span className="adlib-ended">대본으로 돌아옴</span>}
        </h2>
        {!active && (
          <button className="ghost small" onClick={close}>
            닫기
          </button>
        )}
      </header>

      <div className="adlib-cols">
        <div className="adlib-col">
          <div className="adlib-label">
            <span>① 인식된 말 (고쳐서 송출)</span>
            {edited !== null && (
              <button className="ghost small" onClick={unfreeze}>
                최신 인식으로 다시 채우기
              </button>
            )}
          </div>
          <textarea
            value={text1}
            onFocus={freeze}
            onBlur={() => {
              if (focusText !== null && edited === focusText) unfreeze() // 누르기만 하고 안 고침: 다시 자동으로
            }}
            onChange={(e) => {
              setEdited(e.target.value)
              setFocusText(null)
            }}
            onKeyDown={onKey('recognized', text1)}
            placeholder="이탈 뒤 들린 말이 여기에 모입니다"
            rows={2}
          />
          {incoming && (
            <div className="adlib-incoming">
              <span className="muted small">새로 들린 말</span>
              <span className="adlib-incoming-text">{incoming}</span>
              {/* 누를 때 입력창 커서를 잃지 않게 (mousedown 기본 동작인 초점 옮기기를 막음) */}
              <button className="ghost small" onMouseDown={(e) => e.preventDefault()} onClick={appendIncoming}>
                뒤에 붙이기
              </button>
            </div>
          )}
          <div className="adlib-actions">
            <span className="muted small">{status}</span>
            <button onClick={() => send(text1, 'recognized')} disabled={!text1.trim()}>
              송출
            </button>
          </div>
        </div>

        <div className="adlib-col">
          <div className="adlib-label">
            <span>② 직접 작성</span>
          </div>
          <textarea
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            onKeyDown={onKey('manual', manual)}
            placeholder="자막을 직접 입력"
            rows={2}
          />
          <div className="adlib-actions">
            <span />
            <button onClick={() => send(manual, 'manual')} disabled={!manual.trim()}>
              송출
            </button>
          </div>
        </div>
      </div>

      {sent.length > 0 && (
        <ol className="adlib-sent">
          {[...sent]
            .reverse()
            .slice(0, 3)
            .map((s) => ({ ...s, status: deliveryOf(s.n) }))
            .map((s) => (
              <li key={s.n}>
                <time>{clock(s.at)}</time>
                <span className="adlib-src">{SOURCE_LABEL[s.source]}</span>
                <span className="adlib-text">{s.text}</span>
                {s.status.status !== 'sent' && (
                  <span className={`send-done send-done-${s.status.status}`}>{DELIVERY_TAG[s.status.status]}</span>
                )}
                {!isOut(s.status) && (
                  <button className="ghost small" disabled={!onResend} onClick={() => onResend?.(s.n)}>
                    다시 보내기
                  </button>
                )}
              </li>
            ))}
        </ol>
      )}
    </section>
  )
}
