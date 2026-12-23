// 자막 넘기기 자동: 언제 보내고 언제 멈추는지, 멈춘 까닭과 '지금 줄부터 이어가기' (src/assist/AssistScreen.tsx, SendPanel.tsx)

import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AssistScreen } from '../src/assist/AssistScreen'
import type { AutoHold, SendMode } from '../src/assist/SendPanel'
import { STALE_MS } from '../src/settings'
import type { EngineState } from '../src/useEngine'
import { alert, CUES, engineState, position } from './fixtures'

const T0 = 1_000_000

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
})

function assist(first: Partial<EngineState> = {}, firstMode: SendMode = 'auto') {
  let count = 0
  const onSendCue = vi.fn<(id: number, auto: boolean) => number>(() => ++count)
  const onDismiss = vi.fn<(since: number) => void>()
  const onMode = vi.fn<(mode: SendMode) => void>()
  let hold: AutoHold | null = null
  let now = engineState(first)
  let mode = firstMode
  const onAutoHold = (h: AutoHold | null) => {
    hold = h
  }
  const nothing = () => {}
  const sentOk = () => 100
  const ui = () => (
    <AssistScreen
      showName="시험 공연" cues={CUES} input="mic" startedAt={T0} engine={now} threshold={0.6}
      onEnd={nothing} onSay={nothing} onSendSubtitle={sentOk} onResend={nothing} onJump={nothing} onSendCue={onSendCue} onClearScreen={sentOk}
      onDismissDeviation={onDismiss} mode={mode} onMode={onMode} onAutoHold={onAutoHold} sent={[]} listening onListen={nothing}
      adlibConsumedAt={0} active
    />
  )
  const view = render(ui())
  return {
    /** 엔진 상태가 바뀜 */
    engine: (more: Partial<EngineState>) => {
      now = { ...now, ...more }
      view.rerender(ui())
    },
    mode: (next: SendMode) => {
      mode = next
      view.rerender(ui())
    },
    /** 보낸 큐: [번호, 자동이 보냈는지] */
    sent: () => onSendCue.mock.calls,
    why: () => hold?.why ?? null,
    hold: () => hold,
    onDismiss,
    onMode,
  }
}

const at = (id: number, confidence = 0.9) => ({ position: position(id, { confidence }) })
const key = (code: string) => fireEvent.keyDown(document.body, { code })

describe('보내는 때', () => {
  it('추정 위치가 앞으로 가면 줄마다 한 번씩 보낸다', () => {
    const s = assist(at(2))
    s.engine(at(3))
    s.engine(at(3, 0.95))
    s.engine(at(5))
    expect(s.sent()).toEqual([[2, true], [3, true], [5, true]])
    expect(s.why()).toBeNull()
    expect(screen.getByText('자동 송출 중')).toBeTruthy()
  })

  it('수동이면 보내지 않고, 자동으로 바꾸면 지금 줄부터 보낸다', () => {
    const s = assist(at(2), 'manual')
    s.engine(at(3))
    expect(s.sent()).toEqual([])
    expect(s.hold()).toBeNull()
    s.mode('auto')
    expect(s.sent()).toEqual([[3, true]])
  })

  it('뒤로 가거나 이미 보낸 줄은 다시 보내지 않는다', () => {
    const s = assist(at(3))
    s.engine(at(2))
    s.engine(at(3))
    expect(s.sent()).toEqual([[3, true]])
    expect(s.why()).toBeNull()
  })

  it('가사는 묶음 첫 줄 번호를 한 번만 보내고, 묶음 뒤 줄부터 이어 간다', () => {
    const s = assist(at(3))
    s.engine(at(6))
    for (const id of [9, 10, 11, 12]) s.engine(at(id))
    expect(s.sent()).toEqual([[3, true], [6, true], [9, true], [12, true]])
  })

  it('보낸 가사 묶음은 줄마다 송출됨이고, 앞 줄로 돌아갔다 와도 다시 보내지 않는다', () => {
    const s = assist(at(6), 'manual')
    s.engine(at(9))
    key('Space')
    expect(screen.getAllByText('송출됨', { selector: '.tag-sent' })).toHaveLength(3)
    key('ArrowUp')
    s.mode('auto')
    s.engine(at(10))
    expect(s.sent()).toEqual([[9, false], [8, false]])
  })

  it('복귀하면 복귀 큐를 보내고, 복귀 큐를 크게 보여 주는 10초 안에도 앞으로 가면 따라간다', () => {
    const s = assist(at(3))
    s.engine({ deviation: alert('adlib', T0), deviationAt: T0 })
    s.engine({ ...at(4), deviation: alert('adlib', T0, 4) })
    s.engine(at(5))
    expect(s.sent()).toEqual([[3, true], [4, true], [5, true]])
  })
})

describe('멈추는 때', () => {
  it('마지막 송출 줄에서 3줄까지는 보내고 4줄부터는 큰 이동으로 기다린다', () => {
    const s = assist(at(2))
    s.engine(at(5))
    expect(s.sent()).toEqual([[2, true], [5, true]])
    s.engine(at(9))
    expect(s.sent()).toHaveLength(2)
    expect(s.why()).toBe('큰 이동, 직접 송출')
    expect(screen.getByText('자동 멈춤 · 큰 이동, 직접 송출')).toBeTruthy()
  })

  it.each<[string, Partial<EngineState>, string]>([
    ['이탈 중', { deviation: alert('adlib', T0), deviationAt: T0 }, '이탈 중'],
    ['약한 알림', { deviation: alert('adlib', T0, null, true), deviationAt: T0 }, '확인 필요'],
    ['위치 불확실', { position: position(4, { confidence: 0.59 }) }, '위치 불확실'],
    ['연결 끊김', { connection: 'closed' }, '엔진 연결 확인'],
  ])('%s: 까닭을 알리고, 이어가기는 주지 않는다 (큰 이동일 때만)', (_, more, why) => {
    const s = assist(at(3))
    s.engine({ ...at(4), ...more })
    expect(s.sent()).toEqual([[3, true]])
    expect(s.hold()).toEqual({ why, resume: undefined })
    expect(screen.getByText(`자동 멈춤 · ${why}`)).toBeTruthy()
  })

  it('엔진이 5초 넘게 조용하면 멈추고, 다시 오면 이어 간다', () => {
    const s = assist({ ...at(3), lastMessageAt: T0 })
    act(() => vi.advanceTimersByTime(STALE_MS + 1000))
    expect(s.why()).toBe('엔진 연결 확인')
    s.engine({ ...at(4), lastMessageAt: Date.now() })
    expect(s.why()).toBeNull()
    expect(s.sent()).toEqual([[3, true], [4, true]])
  })

  it('이탈 알림을 잘못된 알림으로 닫으면(X) 바로 이어 간다', () => {
    const s = assist(at(3))
    s.engine({ ...at(4), deviation: alert('adlib', T0), deviationAt: T0 })
    key('KeyX')
    expect(s.onDismiss).toHaveBeenCalledExactlyOnceWith(T0)
    expect(s.why()).toBeNull()
    expect(s.sent()).toEqual([[3, true], [4, true]])
  })
})

describe('지금 줄부터 이어가기 (AutoHold.resume)', () => {
  it('공연 중간에 자동을 켜면 큰 이동으로 멈추고, 이어가면 지금 줄을 보낸 뒤 자동으로 이어 간다', () => {
    const s = assist(at(6), 'manual')
    s.mode('auto')
    expect(s.sent()).toEqual([])
    expect(s.why()).toBe('큰 이동, 직접 송출')

    act(() => s.hold()?.resume?.())
    expect(s.sent()).toEqual([[6, false]]) // 오퍼레이터가 누른 것이라 auto 가 아님
    expect(s.hold()).toBeNull()
    s.engine(at(7))
    expect(s.sent()).toEqual([[6, false], [7, true]])
  })

  it('기다리는 사이 줄이 더 지나가면 누를 때의 지금 줄을 보낸다', () => {
    const s = assist(at(5))
    s.engine(at(6))
    s.engine(at(7))
    expect(s.sent()).toEqual([])
    act(() => s.hold()?.resume?.())
    expect(s.sent()).toEqual([[7, false]])
  })

  it('가사 줄에서 이어가면 묶음 첫 줄을 보내고, 같은 묶음 안에서는 다시 안 보낸다', () => {
    const s = assist(at(10))
    act(() => s.hold()?.resume?.())
    s.engine(at(11))
    s.engine(at(12))
    expect(s.sent()).toEqual([[9, false], [12, true]])
  })

  it('팀 화면에서 직접 보내도 풀린다 (Space = 추천 큐)', () => {
    const s = assist(at(6))
    key('Space')
    s.engine(at(7))
    expect(s.sent()).toEqual([[6, false], [7, true]])
    expect(s.hold()).toBeNull()
  })
})

describe('손 송출과 단축키', () => {
  it('↓ 는 마지막으로 보낸 줄의 다음 줄, ↑ 는 앞 줄. 가사는 묶음씩', () => {
    const s = assist({}, 'manual')
    for (const code of ['ArrowDown', 'ArrowDown', 'ArrowUp']) key(code)
    expect(s.sent().map(([id]) => id)).toEqual([1, 2, 1])

    fireEvent.click(screen.getByRole('button', { name: /^송출↓/ }))
    for (let i = 0; i < 6; i++) key('ArrowDown') // 3 ~ 8
    key('ArrowDown') // 가사 묶음
    key('ArrowDown') // 묶음 다음 줄
    key('ArrowDown') // 끝: 보낼 줄 없음
    key('ArrowUp') // 묶음으로
    expect(s.sent().map(([id]) => id).slice(3)).toEqual([2, 3, 4, 5, 6, 7, 8, 9, 12, 9])
  })

  it('송출 버튼은 추천 큐를 보내고 송출됨으로 바뀐다', () => {
    const s = assist(at(4), 'manual')
    fireEvent.click(screen.getByRole('button', { name: /^송출Space/ }))
    expect(s.sent()).toEqual([[4, false]])
    expect(screen.getByRole('button', { name: /^다시 송출/ })).toBeTruthy()
  })

  it('A 는 자동 켜기/끄기, Esc 는 끄기. 입력칸에서는 글자로 쓴다', () => {
    const s = assist(at(4), 'manual')
    key('KeyA')
    s.mode('auto')
    key('KeyA')
    key('Escape')
    expect(s.onMode.mock.calls).toEqual([['auto'], ['manual'], ['manual']])

    const before = s.sent().length
    fireEvent.keyDown(screen.getByLabelText('큐 번호로 위치 맞추기'), { code: 'Space' })
    fireEvent.keyDown(screen.getByLabelText('큐 번호로 위치 맞추기'), { code: 'KeyA' })
    expect(s.sent()).toHaveLength(before)
    expect(s.onMode).toHaveBeenCalledTimes(3)
  })
})
