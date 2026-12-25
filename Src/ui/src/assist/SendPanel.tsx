// 자막 송출. 기본(수동)은 엔진이 추천한 큐를 오퍼레이터가 확인하고 직접 내보낸다 (마지막 판단은 사람).
// '자동'을 켜면 추천 큐가 앞으로 바뀔 때 화면이 바로 보낸다 (AssistScreen. 이탈 중 · 불확실 · 큰 이동이면 멈춤).
// 복귀 직후에는 복귀 큐를 추천한다. 위치가 틀리면 대본 목록에서 줄을 눌러 고친 뒤 송출한다.
// 단축키 (입력칸에 쓰는 중이 아닐 때): Space = 추천 큐, ↓ = 마지막으로 송출한 줄의 다음 줄, ↑ = 그 앞 줄.
// ↓ ↑ 는 추적과 상관없이 대본 순서대로 한 줄씩 넘기는 손 송출용 (클릭 → 송출을 키 하나로).
// 오롯플래닛 관객 화면은 신호 하나에 한 줄만 띄워서, 송출 버튼 한 번에 그 줄 하나만 보낸다.
// 노래 가사만 3 ~ 4줄 묶음을 한 번에 띄운다 (묶음 첫 줄 번호를 보냄. '가사 N줄 함께' 표시).
// 추천 큐 바로 뒤의 짧은 대사는 '곧 나올 짧은 줄'로 미리 보여 주고 줄마다 따로 송출한다 (추적이 건너뛰기 쉬움).
// 추천 큐 바로 뒤에 상황 설명 줄(음향 · 암전 · 안내)이 있으면 '다음 상황 자막'으로 함께 보여 준다.
// 엔진은 대사 · 가사만 따라가서 이 줄은 추천되지 않으므로, 오퍼레이터가 소리를 듣고 따로 누른다.
// 지나간 줄(추적이 화면에 안 띄우고 지나간 줄)은 이미 말한 줄이라 참고로만 보여 주고 보내지 않는다.

import { useEffect, useRef } from 'react'
import type { Cue } from '../cues'
import { DELIVERY_TAG, isOut, type Delivery } from '../delivery'
import { SHORTCUT_HELP, shortcutEvent } from '../shortcuts'

export type SendMode = 'manual' | 'auto'

/** 자동인데 지금 보내지 않고 기다리는 까닭 */
export interface AutoHold {
  why: string
  /** 오퍼레이터가 누르면 지금 줄을 보내서 자동을 이어 간다. 큰 이동이거나 지금 줄이 안 나갔을 수 있을 때만 (팝업 화면에는 손 송출이 없어서) */
  resume?: () => void
  /** 지금 줄을 보냈는데 안 나갔을 수 있어서 멈춤 (같은 연결이 풀리고 배우가 아직 그 줄이면 저절로 다시 보냄) */
  unsure?: boolean
}

interface Props {
  /** 송출할 추천 큐 */
  cue: Cue | undefined
  /** 추천 큐가 엔진이 앞당겨 띄운 줄인지 (배우가 아직 말하지 않은 줄). 손으로는 먼저 보낼 수 있고, 자동은 들린 뒤에 보낸다 */
  ahead?: boolean
  /** 곧 나올 짧은 줄 (추천 큐 바로 뒤의 짧은 대사) */
  followers: Cue[]
  /** 지나간 줄 (추적이 화면에 안 띄우고 지나간 줄). 참고로만 보여 줌 */
  passed: Cue[]
  /** 다음 상황 자막: 추천 큐 바로 뒤의 상황 설명 줄 중 아직 송출하지 않은 첫 줄 */
  desc: Cue | undefined
  /** 이번 회차에 송출한 대본 큐마다 관객에게 나갔는지 */
  delivery: Map<number, Delivery>
  /** 대본 이탈 중이면 추천이 오래된 위치일 수 있음 */
  deviating: boolean
  /** ↓: 마지막으로 송출한 줄의 다음 줄 (아직 안 보냈으면 첫 줄) */
  next: Cue | undefined
  /** 다음 줄 뒤로 미리 보여 주는 줄들 (송출하지 않고 보기만) */
  after: Cue[]
  /** ↑: 마지막으로 송출한 줄의 앞 줄 */
  prev: Cue | undefined
  /** 자막 넘기기 수동 / 자동 */
  mode: SendMode
  /** 자동인데 지금 보내지 않고 기다리는 까닭 (없으면 null) */
  autoHold: string | null
  /** 그 줄 하나를 송출 (가사는 그 줄이 든 묶음) */
  onSend: (cue: Cue) => void
  /** 그 줄을 보내면 관객 화면에 함께 뜨는 줄 수 (가사 묶음. 나머지는 1) */
  blockSize?: (cue: Cue) => number
}

/** 가사 묶음이면 '가사 N줄 함께' 표시 */
function BlockTag({ size }: { size: number }) {
  return size > 1 ? <span className="send-block">가사 {size}줄 함께</span> : null
}

const KEY_TARGET = { Space: 'cue', ArrowDown: 'next', ArrowUp: 'prev' } as const

export function SendPanel(props: Props) {
  const { cue, ahead, followers, passed, desc, delivery, deviating, next, after, prev, mode, autoHold, onSend } = props
  const blockSize = props.blockSize ?? (() => 1)
  // 단축키 처리는 최신 값으로 (매번 리스너를 다시 달지 않게)
  const latest = useRef({ cue, next, prev, onSend })
  useEffect(() => {
    latest.current = { cue, next, prev, onSend }
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = KEY_TARGET[e.code as keyof typeof KEY_TARGET]
      if (!target || !shortcutEvent(e)) return
      const { onSend: send, ...lines } = latest.current
      const c = lines[target]
      if (!c) return
      // 다른 버튼(회차 종료 등)에 포커스가 있어도 송출만 하고 그 버튼은 누르지 않게, ↑ ↓ 로 목록이 스크롤되지 않게 한다
      e.preventDefault()
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
      send(c)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const sent = cue && delivery.get(cue.id)?.status
  const upcoming = followers.filter((f) => !isOut(delivery.get(f.id)))
  // 다음 줄(↓)이 추천 큐 · 곧 나올 짧은 줄 · 다음 상황 자막과 같으면 그 줄에 키만 같이 적고 따로 안 보여 준다
  const nextShown = next !== undefined && next.id !== cue?.id && !upcoming.some((f) => f.id === next.id) && next.id !== desc?.id

  return (
    <section className={`panel send ${deviating ? 'send-deviating' : ''}`} aria-label="자막 송출">
      <div className="send-head">
        <h2>{deviating ? '추천 큐 · 이탈 중 (확인 필요)' : '추천 큐'}</h2>
        <span className="send-head-tags">
          {mode === 'auto' && (
            <span className={`send-mode${autoHold ? ' send-mode-hold' : ''}`}>
              {autoHold ? `자동 멈춤 · ${autoHold}` : '자동 송출 중'}
            </span>
          )}
          {ahead && <span className="send-ahead">아직 안 들림</span>}
          {sent && <span className={`send-done send-done-${sent}`}>{DELIVERY_TAG[sent]}</span>}
        </span>
      </div>
      <div className="send-row">
        <div className="send-cue">
          {cue ? (
            <>
              <span className="send-id">#{cue.id}</span>
              <span className="send-text">
                {passed.map((p) => (
                  <span key={p.id} className="send-passed" title="추적이 화면에 안 띄우고 지나간 줄. 이미 말한 줄이라 보내지 않습니다">
                    #{p.id} (지나간 줄) {p.text}
                  </span>
                ))}
                {cue.text}
                <BlockTag size={blockSize(cue)} />
              </span>
            </>
          ) : (
            <span className="send-text muted">추천할 위치를 기다리는 중</span>
          )}
        </div>
        <button className="send-button" disabled={!cue} onClick={() => cue && onSend(cue)}>
          {sent ? '다시 송출' : '송출'}
          <span className="send-key">Space{next?.id === cue?.id ? ' · ↓' : ''}</span>
        </button>
      </div>
      {nextShown && (
        <div className="send-row send-desc send-next">
          <div className="send-cue">
            <span className="send-desc-label">마지막으로 송출한 줄의 다음 줄 (한 줄 뒤로는 ↑)</span>
            <span className="send-desc-text">
              #{next.id} {next.text}
              <BlockTag size={blockSize(next)} />
            </span>
          </div>
          <button className="send-next-button" onClick={() => onSend(next)}>
            송출
            <span className="send-key">↓</span>
          </button>
        </div>
      )}
      {upcoming.map((f) => (
        <div key={f.id} className="send-row send-desc">
          <div className="send-cue">
            <span className="send-desc-label">곧 나올 짧은 줄</span>
            <span className="send-desc-text">
              #{f.id} {f.text}
            </span>
          </div>
          <button className="send-desc-button" onClick={() => onSend(f)}>
            송출
            {f.id === next?.id && <span className="send-key">↓</span>}
          </button>
        </div>
      ))}

      {next && after.length > 0 && (
        <div className="send-after">
          <span className="send-desc-label">그다음 (미리 보기, ↓ 를 누를 때마다 한 줄씩. 가사는 묶음씩)</span>
          <ol>
            {after.map((c) => (
              <li key={c.id}>
                <span className="send-after-id">#{c.id}</span> {c.text}
              </li>
            ))}
          </ol>
        </div>
      )}

      {desc && (
        <div className="send-row send-desc">
          <div className="send-cue">
            <span className="send-desc-label">다음 상황 자막</span>
            <span className={`send-desc-text${desc.type === 'notice' ? '' : ' phone-desc'}`}>
              #{desc.id} {desc.text}
            </span>
          </div>
          <button className="send-desc-button" onClick={() => onSend(desc)}>
            송출
            {desc.id === next?.id && <span className="send-key">↓</span>}
          </button>
        </div>
      )}
      <p className="send-keys" aria-label="단축키">
        {SHORTCUT_HELP.map(([key, what]) => (
          <span key={key}>
            <kbd>{key}</kbd> {what}
          </span>
        ))}
      </p>
    </section>
  )
}
