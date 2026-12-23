// 관객 화면과 엔진의 연결 (/audience, 받기만 함). 끊기면 다시 붙고, 끊겼다는 신호도 없이 죽은 연결은 스스로 알아채 버린다.
// 휴대폰이 잠들었다 깨거나 공유기를 옮겨 타면 onclose 가 안 올 수 있다. 예전에는 그때부터 '연결됨'인 채 옛 자막에 멈춰 있었음 (12/24)

import { useEffect, useState } from 'react'
import type { AudienceSubtitle } from '../protocol'
import { AUDIENCE_URL, newClientId } from '../useEngine'

export type AudienceLink = 'connecting' | 'open' | 'closed'

/** 이 시간 동안 아무것도 안 오면 죽은 연결로 본다. 엔진은 link.ping 을 5초마다 보내므로 두 번을 놓치고도 남는 시간이다.
 *  엔진이 잠깐 바빠도(대본 열기, 노트북 음성인식) 휴대폰들이 한꺼번에 다시 붙지 않게 넉넉히 둔다 */
const QUIET_MS = 15000
const CHECK_MS = 1000
/** 붙기 시작해 이 시간 안에 첫 메시지가 안 오면 버리고 다시 시도한다. 맡겨 두면 크롬은 4분을 기다림 */
const OPEN_MS = 8000
const RETRY_STEP_MS = 1000
const RETRY_MAX_MS = 5000

export function useAudience() {
  const [sub, setSub] = useState<AudienceSubtitle | null>(null)
  const [link, setLink] = useState<AudienceLink>('connecting')

  useEffect(() => {
    // 다시 붙을 때 엔진이 죽은 예전 연결의 자리를 바로 넘겨주게 하는 번호. 저장하지 않는다: 탭을 복제하면 저장한 것까지 복사돼 두 화면이 서로 밀어낸다
    const url = `${AUDIENCE_URL}${AUDIENCE_URL.includes('?') ? '&' : '?'}phone=${newClientId()}`
    let ws: WebSocket | null = null
    let retryTimer: ReturnType<typeof setTimeout> | undefined
    let openTimer: ReturnType<typeof setTimeout> | undefined
    let tries = 0
    /** 지금 연결에서 마지막으로 무엇이든 받은 때. link.ping 이 한 번도 안 온 연결(예전 엔진)이면 null 이고 지켜보지 않는다.
     *  performance.now 는 기기가 잠든 동안 멈추는 브라우저가 있어 Date.now 로 잰다 */
    let heardAt: number | null = null
    /** 조용한 것을 처음 본 때. 깨어난 화면은 쌓인 메시지보다 이 확인이 먼저 돌 수 있어, 잠시 뒤 한 번 더 보고 버린다 */
    let quietAt: number | null = null

    /** 지금 연결에서 손을 뗀다. 늦게 오는 메시지 · 닫힘이 새 연결의 상태를 바꾸지 않게 */
    const drop = () => {
      clearTimeout(openTimer)
      heardAt = quietAt = null
      if (!ws) return
      ws.onmessage = ws.onclose = null
      ws.close()
      ws = null
    }
    const retry = () => {
      drop()
      setLink('closed')
      tries += 1
      // 공유기나 엔진이 돌아왔을 때 휴대폰 200대가 같은 때에 붙지 않게 앞뒤로 절반씩 흩는다
      retryTimer = setTimeout(connect, Math.min(RETRY_MAX_MS, RETRY_STEP_MS * tries) * (0.5 + Math.random()))
    }
    const connect = () => {
      clearTimeout(retryTimer)
      setLink('connecting')
      ws = new WebSocket(url)
      openTimer = setTimeout(retry, OPEN_MS)
      ws.onmessage = (e) => {
        clearTimeout(openTimer)
        tries = 0
        quietAt = null
        if (heardAt !== null) heardAt = Date.now()
        setLink('open')
        try {
          const msg = JSON.parse(String(e.data)) as AudienceSubtitle | { type: 'link.ping' }
          if (msg.type === 'link.ping') heardAt = Date.now()
          if (msg.type !== 'audience.subtitle') return
          // 엔진이 꺼졌다 켜지면 무엇이 떠 있었는지 몰라서 회차 이름 없는 빈 상태를 보낸다. 그때는 보이던 자막을 그대로 둔다
          // (예전에는 다음 송출 전까지 '자막이 여기에 나옵니다'로 바뀌었음, QA 12/23). 새 회차가 시작된 것이면 이름이 있다
          setSub((now) => (now && msg.kind === 'none' && msg.show_id === null ? now : msg))
        } catch {
          // 모르는 메시지는 무시
        }
      }
      ws.onclose = retry
    }

    const check = () => {
      const now = Date.now()
      if (heardAt === null || Math.abs(now - heardAt) < QUIET_MS) return
      if (quietAt === null) {
        quietAt = now
        setLink('closed')
      } else if (Math.abs(now - quietAt) >= CHECK_MS / 2) retry()   // 깨어난 기기가 시각을 뒤로 맞춰도
    }
    /** 화면을 다시 보거나 네트워크가 돌아옴: 기다리던 중이면 바로 붙고, 붙어 있으면 바로 확인한다 */
    const wake = () => {
      if (document.visibilityState !== 'visible') return
      if (ws) check()
      else connect()
    }

    connect()
    const checkTimer = setInterval(check, CHECK_MS)
    document.addEventListener('visibilitychange', wake)
    window.addEventListener('online', wake)
    return () => {
      document.removeEventListener('visibilitychange', wake)
      window.removeEventListener('online', wake)
      clearInterval(checkTimer)
      clearTimeout(retryTimer)
      drop()
    }
  }, [])

  return { sub, link }
}
