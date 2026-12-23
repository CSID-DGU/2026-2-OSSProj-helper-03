// 관객 휴대폰 자막 화면. 보조 화면 주소에 ?view=audience 를 붙여 휴대폰으로 열면 오퍼레이터가 송출한 자막만 크게 보인다.
// 엔진의 /audience 에 붙어(접속 코드 없음, 보기만) audience.subtitle 을 받을 때마다 바꾼다. 끊기면 1 ~ 5초 간격으로 다시 붙는다.
// 어두운 객석에서 눈부시지 않게 검은 바탕에 흰 글자(상황 설명은 주황), 화면이 꺼지지 않게 Wake Lock 을 건다 (되는 브라우저만).

import { useEffect, useState, type CSSProperties } from 'react'
import type { AudienceSubtitle } from '../protocol'
import { SubtitleLines } from '../SubtitleLines'
import { AUDIENCE_URL } from '../useEngine'
import './audience.css'

const SIZE_KEY = 'helper.audience.size'
/** 글자 크기 단계 (기본 1배). 객석에서 휴대폰을 멀리 들거나 시력이 약한 관객도 볼 수 있게 0.5 ~ 3배 */
const SIZES = [0.5, 0.6, 0.7, 0.85, 1, 1.15, 1.3, 1.5, 1.75, 2, 2.25, 2.5, 2.75, 3] as const

function loadSize(): number {
  try {
    const saved = Number(localStorage.getItem(SIZE_KEY))
    if (!Number.isFinite(saved) || saved <= 0) return 1
    // 예전 단계(1.25 등)로 기억된 값은 가장 가까운 단계로
    return SIZES.reduce((best, s) => (Math.abs(s - saved) < Math.abs(best - saved) ? s : best), SIZES[0])
  } catch {
    return 1
  }
}

type Link = 'connecting' | 'open' | 'closed'

export function AudienceView() {
  const [sub, setSub] = useState<AudienceSubtitle | null>(null)
  const [link, setLink] = useState<Link>('connecting')
  const [size, setSize] = useState(loadSize)

  // 엔진에 붙기 (끊기면 다시)
  useEffect(() => {
    let ws: WebSocket | null = null
    let timer: ReturnType<typeof setTimeout> | undefined
    let tries = 0
    let stopped = false
    const connect = () => {
      setLink('connecting')
      ws = new WebSocket(AUDIENCE_URL)
      ws.onopen = () => {
        tries = 0
        setLink('open')
      }
      ws.onmessage = (e) => {
        try {
          const msg = JSON.parse(String(e.data)) as AudienceSubtitle
          if (msg.type !== 'audience.subtitle') return
          // 엔진이 꺼졌다 켜지면 무엇이 떠 있었는지 몰라서 회차 이름 없는 빈 상태를 보낸다. 그때는 보이던 자막을 그대로 둔다
          // (예전에는 다음 송출 전까지 '자막이 여기에 나옵니다'로 바뀌었음, QA 12/23). 새 회차가 시작된 것이면 이름이 있다
          setSub((now) => (now && msg.kind === 'none' && msg.show_id === null ? now : msg))
        } catch {
          // 모르는 메시지는 무시
        }
      }
      ws.onclose = () => {
        if (stopped) return
        setLink('closed')
        tries += 1
        timer = setTimeout(connect, Math.min(5000, 1000 * tries))
      }
    }
    connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      ws?.close()
    }
  }, [])

  // 휴대폰 화면이 꺼지지 않게 (공연 중 자막을 보는 동안). 탭을 다시 보면 다시 건다
  useEffect(() => {
    let lock: WakeLockSentinel | null = null
    const take = async () => {
      try {
        if (document.visibilityState === 'visible' && 'wakeLock' in navigator) lock = await navigator.wakeLock.request('screen')
      } catch {
        // 막혀 있으면 그냥 둠
      }
    }
    void take()
    document.addEventListener('visibilitychange', take)
    return () => {
      document.removeEventListener('visibilitychange', take)
      void lock?.release()
    }
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem(SIZE_KEY, String(size))
    } catch {
      // 저장이 막혀 있으면 이번에만
    }
  }, [size])

  const step = (dir: 1 | -1) => {
    const at = (SIZES as readonly number[]).indexOf(size)
    setSize(SIZES[Math.min(SIZES.length - 1, Math.max(0, at + dir))])
  }

  const kind = sub?.kind ?? 'none'
  return (
    <main className="audience" style={{ '--audience-scale': size } as CSSProperties}>
      <div className="audience-stage" aria-live="polite">
        {kind === 'line' && sub ? (
          <p className={`audience-line${sub.tone === 'desc' ? ' audience-desc' : ''}`}>
            <SubtitleLines text={sub.text} />
          </p>
        ) : kind === 'none' ? (
          <p className="audience-wait">자막이 여기에 나옵니다</p>
        ) : kind === 'end' ? (
          <p className="audience-wait">공연이 끝났습니다</p>
        ) : null}
      </div>
      <footer className="audience-bar">
        <span className={`audience-link audience-link-${link}`}>
          {link === 'open' ? '연결됨' : link === 'connecting' ? '연결 중' : '연결 끊김, 다시 연결 중'}
        </span>
        <span className="audience-size">
          <button onClick={() => step(-1)} aria-label="글자 작게" disabled={size === SIZES[0]}>
            가-
          </button>
          <span className="audience-size-now" aria-live="polite">
            {Math.round(size * 100)}%
          </span>
          <button onClick={() => step(1)} aria-label="글자 크게" disabled={size === SIZES[SIZES.length - 1]}>
            가+
          </button>
        </span>
      </footer>
    </main>
  )
}
