// ③ 대본 목록 + ① 현재 위치와 신뢰도.
// 전체 큐를 그리고 엔진이 추정한 줄을 따라간다. 지금 줄이 목록의 보기 좋은 구간(FOLLOW_BAND)에 있으면 그대로 두고,
// 벗어날 때만 한 번에 옮긴다 (줄마다 목록이 움직이지 않게). 손으로 스크롤하면 잠시 따라가기를 멈춘다.
// 위치 맞추기: 줄을 누르거나 이전/다음 버튼, 큐 번호 칸(단축키 G)으로 추정 위치를 고친다 (엔진에 position.set, 송출 아님).
// 실제 공연은 큐가 1,000개쯤이라 위치를 잃으면 스크롤로 찾기 어려워서 번호로 바로 간다.

import { useEffect, useMemo, useRef, useState } from 'react'
import { CUE_TYPE_LABEL, type Cue } from '../cues'
import { DELIVERY_TAG, type Delivery } from '../delivery'
import { FOLLOW_AT, FOLLOW_BAND, MANUAL_SCROLL_PAUSE_MS } from '../settings'
import { shortcutEvent } from '../shortcuts'

interface Props {
  cues: Cue[]
  currentId: number | null
  /** 실제로 들은 줄의 신뢰도 (보통은 지금 줄) */
  confidence: number | null
  /** 지금 줄이 엔진이 앞당겨 띄운 줄인지: 배우가 곧 말할 것으로 본 줄이고 아직 들리지 않았다 */
  ahead?: boolean
  /** 신뢰도가 이 값 미만이면 '불확실' 표시 */
  threshold: number
  /** 크게 보여 주는 중인 복귀 큐 */
  returnId: number | null
  /** 음향 입력이 없으면 현재 줄 표시를 흐리게 */
  paused: boolean
  /** 곧 나올 짧은 줄 (지금 줄 바로 뒤의 짧은 대사. 송출 칸에서 따로 송출) */
  followerIds: number[]
  /** 이번 회차에 송출한 대본 큐마다 관객에게 나갔는지 */
  delivery: Map<number, Delivery>
  /** 위치 맞추기: 이 큐로 추정 위치를 옮긴다 */
  onJump: (cueId: number) => void
  /** 화면에 보이는지. 팝업을 보는 동안 숨어 있으면 목록 높이가 0이라 따라가지 못해서, 다시 보일 때 지금 줄로 옮긴다 */
  visible?: boolean
}

export function ScriptList({ cues, currentId, confidence, ahead = false, threshold, returnId, paused, followerIds, delivery, onJump, visible = true }: Props) {
  const listRef = useRef<HTMLOListElement>(null)
  const rowRefs = useRef(new Map<number, HTMLLIElement>())
  const [manualUntil, setManualUntil] = useState(0)
  const following = manualUntil === 0
  const jumpRef = useRef<HTMLInputElement>(null)
  const [jumpText, setJumpText] = useState('')
  const [jumpMiss, setJumpMiss] = useState(false)

  // G (또는 /) = 큐 번호 칸으로
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.code !== 'KeyG' && e.key !== '/') || !shortcutEvent(e)) return
      e.preventDefault()
      jumpRef.current?.focus()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // 손으로 스크롤한 뒤 일정 시간이 지나면 다시 따라간다
  useEffect(() => {
    if (manualUntil === 0) return
    const timer = setTimeout(() => setManualUntil(0), Math.max(0, manualUntil - Date.now()))
    return () => clearTimeout(timer)
  }, [manualUntil])

  // scrollIntoView는 페이지까지 스크롤해 알림 카드를 밀어내므로, 목록 안에서만 스크롤한다
  useEffect(() => {
    const list = listRef.current
    const row = currentId === null ? undefined : rowRefs.current.get(currentId)
    if (!following || !visible || !list || !row) return
    const view = list.clientHeight
    const at = row.offsetTop - list.scrollTop // 지금 줄이 보이는 자리 (목록 위에서부터 px)
    if (at >= view * FOLLOW_BAND[0] && at + row.offsetHeight <= view * FOLLOW_BAND[1]) return // 보기 좋은 구간 안: 그대로
    list.scrollTo({ top: Math.max(0, row.offsetTop - view * FOLLOW_AT), behavior: 'smooth' })
  }, [currentId, following, visible])

  const pauseFollowing = () => setManualUntil(Date.now() + MANUAL_SCROLL_PAUSE_MS)
  const resumeFollowing = () => setManualUntil(0)

  // 이전 / 다음은 엔진이 따라가는 줄(대사 · 가사)끼리만
  const spoken = useMemo(() => cues.filter((c) => c.type === 'dialogue' || c.type === 'lyric'), [cues])
  const at = spoken.findIndex((c) => c.id === currentId)
  const prev = at > 0 ? spoken[at - 1] : undefined
  const next = at >= 0 ? spoken[at + 1] : spoken[0]
  const jump = (cueId: number) => {
    resumeFollowing()
    onJump(cueId)
  }

  const uncertain = confidence !== null && confidence < threshold

  // 큐 번호 칸: Enter 로 그 번호로 위치 맞추기. 없는 번호면 칸을 빨갛게. 끝나면 초점을 빼서 ↓ ↑ Space 가 바로 쓰이게
  const submitJump = () => {
    const id = Number(jumpText.replace(/[^0-9]/g, ''))
    if (!jumpText.trim() || !cues.some((c) => c.id === id)) {
      setJumpMiss(true)
      return
    }
    jump(id)
    setJumpText('')
    setJumpMiss(false)
    jumpRef.current?.blur()
  }

  return (
    <section className="panel script">
      <header className="panel-head">
        <h2>대본 목록</h2>
        <div className="script-nav">
          <input
            ref={jumpRef}
            className={`cue-jump${jumpMiss ? ' cue-jump-miss' : ''}`}
            inputMode="numeric"
            placeholder="큐 번호 (G)"
            aria-label="큐 번호로 위치 맞추기"
            title="큐 번호를 치고 Enter: 추정 위치를 그 줄로 맞춤 (송출은 아님). 단축키 G"
            value={jumpText}
            onChange={(e) => {
              setJumpText(e.target.value)
              setJumpMiss(false)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') submitJump()
              else if (e.key === 'Escape') {
                setJumpText('')
                setJumpMiss(false)
                e.currentTarget.blur()
              }
            }}
          />
          {!following && (
            <button className="ghost small" onClick={resumeFollowing}>
              현재 위치로
            </button>
          )}
          <button
            className="ghost small"
            disabled={!prev}
            onClick={() => prev && jump(prev.id)}
            title="추정 위치를 한 줄 위로 맞추기"
          >
            ◀ 이전
          </button>
          <button
            className="ghost small"
            disabled={!next}
            onClick={() => next && jump(next.id)}
            title="추정 위치를 한 줄 아래로 맞추기"
          >
            다음 ▶
          </button>
        </div>
      </header>
      <ol ref={listRef} className="script-list" onWheel={pauseFollowing} onTouchMove={pauseFollowing}>
        {cues.map((cue) => {
          const isCurrent = cue.id === currentId
          const isReturn = cue.id === returnId
          const isFollower = followerIds.includes(cue.id)
          const sent = delivery.get(cue.id)?.status
          const classes = [
            'cue',
            `cue-${cue.type}`,
            isCurrent && 'cue-current',
            isCurrent && uncertain && 'cue-uncertain',
            isCurrent && ahead && !uncertain && 'cue-ahead',
            isCurrent && paused && 'cue-paused',
            isReturn && 'cue-return',
            isFollower && 'cue-follower',
          ]
            .filter(Boolean)
            .join(' ')

          return (
            <li
              key={cue.id}
              ref={(el) => {
                if (el) rowRefs.current.set(cue.id, el)
                else rowRefs.current.delete(cue.id)
              }}
              className={classes}
              aria-current={isCurrent ? 'true' : undefined}
              role="button"
              tabIndex={0}
              title="누르면 여기로 위치 맞추기"
              onClick={() => jump(cue.id)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') jump(cue.id)
              }}
            >
              <span className="cue-id">#{cue.id}</span>
              <span className="cue-text">
                {cue.type === 'lyric' && !cue.text.startsWith('♪') && <span aria-label="가사">♪ </span>}
                {cue.type !== 'dialogue' && cue.type !== 'lyric' && (
                  <span className="cue-type">{CUE_TYPE_LABEL[cue.type]}</span>
                )}
                {cue.text}
                {cue.speaker && <span className="cue-speaker">{cue.speaker}</span>}
              </span>
              <span className="cue-tags">
                {isReturn && <span className="cue-tag tag-return">복귀</span>}
                {sent && <span className={`cue-tag tag-sent tag-sent-${sent}`}>{DELIVERY_TAG[sent]}</span>}
                {isFollower && <span className="cue-tag">곧 나옴</span>}
                {isCurrent && confidence !== null && (
                  <span className="cue-tag">
                    {ahead && !uncertain ? '예상 위치 (아직 안 들림)' : `${uncertain ? '불확실' : '추정 위치'} · 신뢰도 ${confidence.toFixed(2)}`}
                  </span>
                )}
              </span>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
