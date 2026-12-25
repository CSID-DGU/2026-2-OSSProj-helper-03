// 관객 휴대폰 자막 화면 (src/audience/AudienceView.tsx)

import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AudienceView } from '../src/audience/AudienceView'
import type { AudienceSubtitle } from '../src/protocol'
import { FakeSocket } from './fakeSocket'

const shown = () => document.querySelector('.audience-stage')?.textContent
const show = (kind: AudienceSubtitle['kind'], show_id: string | null, text = '') => {
  const msg: AudienceSubtitle = { type: 'audience.subtitle', show_id, kind, text, tone: 'line', at: 0 }
  FakeSocket.last.emitRaw(JSON.stringify(msg))
}
/** 엔진이 꺼졌다 켜져 다시 붙음 */
const reconnect = () => {
  FakeSocket.last.drop()
  act(() => vi.advanceTimersByTime(1000))
  FakeSocket.last.open()
}

beforeEach(() => {
  vi.useFakeTimers()
  render(<AudienceView />)
  FakeSocket.last.open()
})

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
