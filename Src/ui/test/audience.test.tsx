// 관객 휴대폰 자막 화면 (src/audience/AudienceView.tsx)

import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AudienceView } from '../src/audience/AudienceView'
import type { AudienceSubtitle } from '../src/protocol'
import { FakeSocket } from './fakeSocket'

const shown = () => document.querySelector('.audience-stage')?.textContent
const label = () => document.querySelector('.audience-link')?.textContent
const pass = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const show = (kind: AudienceSubtitle['kind'], show_id: string | null, text = '') => {
  const msg: AudienceSubtitle = { type: 'audience.subtitle', show_id, kind, text, tone: 'line', at: 0 }
  FakeSocket.last.emitRaw(JSON.stringify(msg))
}
const ping = () => FakeSocket.last.emitRaw('{"type":"link.ping"}')
/** 엔진이 붙은 휴대폰에 하는 것: 첫 신호, 그다음 지금 자막 */
const greet = (text = '') => {
  FakeSocket.last.open()
  ping()
  show(text ? 'line' : 'none', text ? '공연' : null, text)
}
/** 엔진이 꺼졌다 켜져 다시 붙음 */
const reconnect = () => {
  FakeSocket.last.drop()
  pass(1500)
  FakeSocket.last.open()
}
/** 화면이 보이거나 가려짐 */
const look = (state: DocumentVisibilityState) => {
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state)
  act(() => void document.dispatchEvent(new Event('visibilitychange')))
}

let page: ReturnType<typeof render>
beforeEach(() => {
  vi.useFakeTimers()
  page = render(<AudienceView />)
  FakeSocket.last.open()
})
afterEach(() => vi.restoreAllMocks())

describe('엔진이 꺼졌다 켜지면', () => {
  it('보이던 자막을 그대로 둔다. 새 엔진은 무엇이 떠 있었는지 몰라 빈 상태를 보낸다', () => {
    show('none', null)
    expect(shown()).toBe('자막이 여기에 나옵니다')
    show('line', '공연', '창문을 닫을까')
    reconnect()
    show('none', null)
    expect(shown()).toBe('창문을 닫을까')
    show('line', '공연', '아니 조금만 더 열어 두자')
    expect(shown()).toBe('아니 조금만 더 열어 두자')
  })

  it('새 회차가 시작된 것이면 빈 안내로 바뀐다', () => {
    show('line', '공연', '창문을 닫을까')
    show('none', '다음 공연')
    expect(shown()).toBe('자막이 여기에 나옵니다')
  })
})

describe('끊겼다는 신호도 없이 죽은 연결', () => {
  it('15초 동안 아무것도 안 오면 버리고 다시 붙어 지금 자막을 받는다', () => {
    greet('첫 자막')
    const dead = FakeSocket.last
    pass(14_000)
    expect(label()).toBe('연결됨')
    pass(2_000)
    expect(label()).toBe('연결 끊김, 다시 연결 중')
    pass(2_500)
    expect(FakeSocket.all).toHaveLength(2)
    expect(dead.readyState).toBe(FakeSocket.CLOSED)
    expect(shown()).toBe('첫 자막')
    greet('그사이 나간 자막')
    expect([shown(), label()]).toEqual(['그사이 나간 자막', '연결됨'])
    dead.emitRaw(JSON.stringify({ type: 'audience.subtitle', show_id: '공연', kind: 'line', text: '늦게 온 옛 자막', tone: 'line', at: 0 }))
    expect(shown()).toBe('그사이 나간 자막')
  })

  it('신호가 오는 동안에는 자막이 한참 없어도 그대로 둔다', () => {
    greet('쉬는 시간')
    for (let k = 0; k < 120; k++) {
      pass(5_000)
      ping()
    }
    expect(FakeSocket.all).toHaveLength(1)
    pass(12_000)   // 엔진이 잠깐 바빠 두 번을 놓침
    ping()
    pass(12_000)
    expect([FakeSocket.all.length, label()]).toEqual([1, '연결됨'])
  })

  it('신호를 안 보내는 예전 엔진이면 지켜보지 않는다. 새 엔진에서 예전 엔진으로 되돌린 때도', () => {
    show('line', '공연', '예전 엔진')
    pass(600_000)
    look('visible')
    pass(5_000)
    expect([FakeSocket.all.length, label()]).toEqual([1, '연결됨'])
    ping()
    reconnect()
    show('line', '공연', '예전 엔진')
    pass(600_000)
    expect([FakeSocket.all.length, label()]).toEqual([2, '연결됨'])
  })

  it('붙는 중에 응답이 없으면 8초 뒤 버리고 다시 시도한다', () => {
    greet('첫 자막')
    FakeSocket.last.drop()
    pass(1_500)
    expect([FakeSocket.all.length, label()]).toEqual([2, '연결 중'])
    const stuck = FakeSocket.last
    pass(8_000)
    expect(stuck.readyState).toBe(FakeSocket.CLOSED)
    pass(3_000)
    expect(FakeSocket.all).toHaveLength(3)
    greet('그사이 나간 자막')
    pass(10_000)
    expect([FakeSocket.all.length, shown(), label()]).toEqual([3, '그사이 나간 자막', '연결됨'])
  })
})

describe('휴대폰이 잠들었다 깨면', () => {
  it('죽은 연결이면 3초 안에 다시 붙는다', () => {
    greet('첫 자막')
    look('hidden')
    vi.setSystemTime(Date.now() + 600_000)   // 잠든 동안에는 타이머도 안 돎
    look('visible')
    expect(label()).toBe('연결 끊김, 다시 연결 중')
    pass(3_000)
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('살아 있는 연결이면 쌓인 메시지가 뒤늦게 와도 끊지 않는다', () => {
    greet('첫 자막')
    look('hidden')
    vi.setSystemTime(Date.now() + 600_000)
    look('visible')
    show('line', '공연', '잠든 사이 나간 자막')
    ping()
    pass(10_000)
    expect([FakeSocket.all.length, shown(), label()]).toEqual([1, '잠든 사이 나간 자막', '연결됨'])
  })

  it('다시 붙으려고 기다리던 중이면 화면을 보거나 네트워크가 돌아온 때 바로 붙는다. 가려져 있으면 그대로 기다린다', () => {
    greet()
    for (const wake of [() => look('visible'), () => act(() => void window.dispatchEvent(new Event('online')))]) {
      const before = FakeSocket.all.length
      FakeSocket.last.drop()
      look('hidden')
      expect(FakeSocket.all).toHaveLength(before)
      vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
      wake()
      wake()
      expect(FakeSocket.all).toHaveLength(before + 1)
      pass(5_000)   // 기다리던 타이머가 하나 더 붙이지 않는다
      expect(FakeSocket.all).toHaveLength(before + 1)
      greet()
    }
  })
})

describe('다시 붙는 간격', () => {
  /** 끊긴 뒤 새로 붙기까지 (0.1초 단위) */
  const gap = () => {
    const before = FakeSocket.all.length
    let ms = 0
    while (FakeSocket.all.length === before) {
      pass(100)
      ms += 100
    }
    return ms / 1000
  }

  it('휴대폰마다 0.5 ~ 1.5초로 흩어진다', () => {
    greet()
    for (const [random, sec] of [[0, 0.5], [0.5, 1], [0.99, 1.5]]) {
      vi.spyOn(Math, 'random').mockReturnValue(random)
      FakeSocket.last.drop()
      expect(gap()).toBe(sec)
      greet()
    }
  })

  it('자리가 차서 받자마자 닫히면(4429) 5초까지 늘어난다', () => {
    vi.spyOn(Math, 'random').mockReturnValue(0.5)
    const gaps = [1, 2, 3, 4, 5, 6].map(() => {
      FakeSocket.last.drop(4429)
      const sec = gap()
      FakeSocket.last.open()
      return sec
    })
    expect(gaps).toEqual([1, 2, 3, 4, 5, 5])
  })
})

it('조용한 것을 처음 본 뒤 시계가 뒤로 가도 다시 붙는다 (깨어난 휴대폰이 시각을 맞춤)', () => {
  greet('첫 자막')
  while (label() === '연결됨') pass(1000)
  vi.setSystemTime(Date.now() - 600_000)
  pass(3000)
  expect(FakeSocket.all).toHaveLength(2)
})

it('페이지마다 다른 번호를 주소에 붙이고, 다시 붙을 때는 같은 번호를 쓴다 (엔진이 죽은 연결의 자리를 넘겨줌)', () => {
  const phone = () => new URL(FakeSocket.last.url).searchParams.get('phone')
  const first = phone()
  expect(FakeSocket.last.url).toMatch(/^ws:\/\/engine\.test\/audience\?phone=[0-9a-f-]{32,36}$/)
  reconnect()
  expect(phone()).toBe(first)
  render(<AudienceView />)
  expect(phone()).not.toBe(first)
})

it('화면을 떠나면 연결과 타이머가 남지 않는다', () => {
  greet()
  pass(0)   // jsdom 이 저장소에 적으며 거는 타이머
  page.unmount()
  expect(FakeSocket.last.readyState).toBe(FakeSocket.CLOSED)
  expect(vi.getTimerCount()).toBe(0)
  look('visible')
  act(() => void window.dispatchEvent(new Event('online')))
  expect(FakeSocket.all).toHaveLength(1)
})
