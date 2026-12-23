// 엔진 연결과 화면 상태 모으기 (src/useEngine.ts)

import { act, render, renderHook, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DeviationTimeline } from '../src/assist/DeviationTimeline'
import { AUDIENCE_URL, engineUrl, useEngine, type EngineState } from '../src/useEngine'
import { FakeSocket } from './fakeSocket'
import { alert, position } from './fixtures'

const T0 = 1_000_000

/** 연결이 열린 화면 */
function connected() {
  const hook = renderHook(() => useEngine())
  FakeSocket.last.open()
  return { state: () => hook.result.current.state, engine: () => hook.result.current, hook }
}

/** 팀 화면 이탈 기록의 한 줄 */
const timeline = (state: EngineState) => {
  const view = render(<DeviationTimeline log={state.deviationLog} now={Date.now()} />)
  const text = screen.getByRole('listitem').textContent
  view.unmount()
  return text
}

const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
})

describe('이탈 알림', () => {
  it('시작 알림으로 열리고 같은 since 의 복귀 알림으로 닫힌다', () => {
    const { state } = connected()
    FakeSocket.last.emit(position(3), alert('adlib', T0))
    expect(state().deviation).toMatchObject({ since: T0, return_cue_id: null })
    expect(state().deviationLog).toEqual([{ since: T0, deviationType: 'adlib', returnCueId: null, returnedAt: null, soft: false }])

    wait(4000)
    FakeSocket.last.emit(alert('adlib', T0, 4))
    expect(state().deviation?.return_cue_id).toBe(4)
    expect(state().deviationAt).toBe(T0 + 4000)
    expect(state().deviationLog).toEqual([{ since: T0, deviationType: 'adlib', returnCueId: 4, returnedAt: T0 + 4000, soft: false }])
  })

  it('누락 · 반복은 시작 알림 없이 복귀 알림 하나로도 기록된다', () => {
    const { state } = connected()
    FakeSocket.last.emit(alert('skip', T0, 6), alert('repeat', T0 + 1, 3))
    expect(state().deviationLog.map((e) => [e.deviationType, e.returnCueId, e.returnedAt])).toEqual([
      ['skip', 6, T0],
      ['repeat', 3, T0],
    ])
  })

  it('늦게 온 시작 알림이 이미 복귀한 기록을 다시 열지 않는다', () => {
    const { state } = connected()
    FakeSocket.last.emit(alert('adlib', T0), alert('adlib', T0, 5), alert('adlib', T0))
    expect(state().deviationLog).toHaveLength(1)
    expect(state().deviationLog[0].returnCueId).toBe(5)
  })

  it('약한 알림은 soft 로 남고, 이어지면 같은 이탈의 보통 알림으로 바뀐다', () => {
    const { state } = connected()
    FakeSocket.last.emit(alert('adlib', T0, null, true))
    expect(state().deviation?.soft).toBe(true)
    expect(state().deviationLog[0].soft).toBe(true)

    expect(timeline(state())).toContain('(확인)')

    FakeSocket.last.emit(alert('adlib', T0))
    expect(state().deviation?.soft).toBeFalsy()
    expect(timeline(state())).toMatch(/애드리브진행 중/) // 카드가 빨간색이면 기록의 '(확인)'도 바로 빠짐
    FakeSocket.last.emit(alert('adlib', T0, 4))
    expect(state().deviationLog).toEqual([{ since: T0, deviationType: 'adlib', returnCueId: 4, returnedAt: T0, soft: false }])
  })
})

describe('이어서 연 회차 (resumed)', () => {
  it('열려 있던 이탈을 마지막 위치에서 약한 알림으로 닫는다 (복귀 강조 · 추천 고정을 안 하려고)', () => {
    const { state, engine } = connected()
    FakeSocket.last.emit(position(4), alert('adlib', T0))
    act(() => engine().resumed(T0 + 7000))
    expect(state().deviation).toMatchObject({ since: T0, return_cue_id: 4, soft: true })
    expect(state().deviationAt).toBe(T0 + 7000)
    expect(state().deviationLog).toEqual([{ since: T0, deviationType: 'adlib', returnCueId: 4, returnedAt: T0 + 7000, soft: true }])
  })

  it('위치를 모르면 알림을 지우고, 기록은 돌아온 줄 없이 닫는다', () => {
    const { state, engine } = connected()
    FakeSocket.last.emit(alert('adlib', T0))
    act(() => engine().resumed(T0 + 7000))
    expect(state().deviation).toBeNull()
    expect(state().deviationAt).toBeNull()
    expect(state().deviationLog).toEqual([{ since: T0, deviationType: 'adlib', returnCueId: null, returnedAt: T0 + 7000, soft: false }])
    wait(600_000)
    expect(timeline(state())).toMatch(/애드리브7초$/) // '진행 중'도, 없는 줄 번호도 안 나옴

    FakeSocket.last.emit(alert('adlib', T0)) // 늦게 온 시작 알림이 다시 열지 않음
    expect(state().deviationLog[0].returnedAt).toBe(T0 + 7000)
  })

  it('열린 이탈이 없거나 이미 복귀했으면 아무것도 바꾸지 않는다', () => {
    const { state, engine } = connected()
    FakeSocket.last.emit(position(4))
    let before = state()
    act(() => engine().resumed(T0 + 1))
    before = { ...before, resuming: true } // 이어서 연 회차라는 표시만 남는다
    expect(state()).toEqual(before)

    FakeSocket.last.emit(alert('skip', T0, 6))
    before = state()
    act(() => engine().resumed(T0 + 2))
    expect(state()).toEqual(before)
  })
})

describe('위치와 인식 기록', () => {
  it('지나간 줄은 위치가 바뀔 때만 바꾼다 (같은 줄에 머무는 갱신에는 그대로)', () => {
    const { state } = connected()
    FakeSocket.last.emit(position(3), position(6, { passed_ids: [4, 5] }))
    expect(state().passedIds).toEqual([4, 5])
    FakeSocket.last.emit(position(6))
    expect(state().passedIds).toEqual([4, 5])
    FakeSocket.last.emit(position(7))
    expect(state().passedIds).toEqual([])
  })

  it('인식 글자가 있는 갱신만, 바로 앞과 같은 큐 · 같은 글자면 한 번만 남긴다', () => {
    const { state } = connected()
    FakeSocket.last.emit(
      position(3),
      position(3, { transcript: '  창문을  ', latency_ms: 700 }),
      position(3, { transcript: '창문을' }),
      position(3, { transcript: '   ' }),
      position(4, { transcript: '창문을' }),
    )
    expect(state().recognitionLog.map((e) => [e.cueId, e.transcript])).toEqual([
      [3, '창문을'],
      [4, '창문을'],
    ])
    expect(state().recognitionLog[0]).toMatchObject({ at: T0, heardAt: T0 - 700 })
  })

  it('인식 기록은 최근 300개만 남긴다', () => {
    const { state } = connected()
    FakeSocket.last.emit(...Array.from({ length: 305 }, (_, i) => position(3, { transcript: `말 ${i}` })))
    expect(state().recognitionLog).toHaveLength(300)
    expect(state().recognitionLog[0].transcript).toBe('말 5')
  })

  it('엔진 오류는 받은 시각과 함께, 모르는 메시지는 무시한다', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { state } = connected()
    FakeSocket.last.emitRaw('{깨진 글자')
    FakeSocket.last.emitRaw(JSON.stringify({ type: 'something.new' }))
    expect(state().lastMessageAt).toBeNull()
    expect(warn).toHaveBeenCalledTimes(2)

    FakeSocket.last.emit({ type: 'engine.error', message: '인식 실패', during: 'recognize' })
    expect(state().error).toEqual({ type: 'engine.error', message: '인식 실패', during: 'recognize', at: T0 })
  })
})

describe('연결', () => {
  it('끊기면 1 · 2 · 4 · 5 · 5초 뒤에 다시 붙고, 열리면 처음 간격으로 돌아간다', () => {
    const { state } = connected()
    let opened = 1
    for (const sec of [1, 2, 4, 5, 5]) {
      FakeSocket.last.drop()
      expect(state().connection).toBe('closed')
      wait(sec * 1000 - 1)
      expect(FakeSocket.all).toHaveLength(opened)
      wait(1)
      expect(FakeSocket.all).toHaveLength(++opened)
      expect(state().connection).toBe('connecting')
    }
    FakeSocket.last.open()
    FakeSocket.last.drop()
    wait(1000)
    expect(FakeSocket.all).toHaveLength(opened + 1)
  })

  it('다시 붙으면 opens 가 늘고, 끊기기 전 위치 · 이탈 · 인식 기록은 그대로다', () => {
    const { state } = connected()
    expect(state()).toMatchObject({ connection: 'open', opens: 1 })
    FakeSocket.last.emit(position(5, { transcript: '차를 끓일게' }), alert('adlib', T0))
    FakeSocket.last.drop()
    wait(1000)
    FakeSocket.last.open()
    expect(state()).toMatchObject({ connection: 'open', opens: 2 })
    expect(state().position?.cue_id).toBe(5)
    expect(state().deviation?.since).toBe(T0)
    expect(state().recognitionLog).toHaveLength(1)
  })

  it('접속 코드가 틀렸다고 닫으면(4401) 다시 붙지 않는다', () => {
    const { state } = connected()
    FakeSocket.last.drop(4401)
    expect(state().connection).toBe('denied')
    wait(60_000)
    expect(FakeSocket.all).toHaveLength(1)
  })

  it('화면을 닫으면 연결을 닫고 다시 붙지 않는다', () => {
    const { hook } = connected()
    hook.unmount()
    expect(FakeSocket.last.readyState).toBe(FakeSocket.CLOSED)
    wait(60_000)
    expect(FakeSocket.all).toHaveLength(1)
  })

  it('주소(접속 코드)가 바뀌면 예전 연결은 닫고 새로 붙는다', () => {
    const hook = renderHook(({ url }) => useEngine(url), { initialProps: { url: engineUrl('') } })
    FakeSocket.last.open()
    hook.rerender({ url: engineUrl('가 1') })
    expect(FakeSocket.all.map((s) => s.url)).toEqual(['ws://engine.test/ws', 'ws://engine.test/ws?code=%EA%B0%80%201'])
    expect(FakeSocket.all[0].readyState).toBe(FakeSocket.CLOSED)
    wait(60_000)
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('열려 있을 때만 보내고, 보냈는지 알려 준다', () => {
    const { engine } = connected()
    expect(engine().send({ type: 'screen.clear' })).toBe(true)
    engine().sendAudio(new ArrayBuffer(4))
    expect(FakeSocket.last.sent).toEqual([{ type: 'screen.clear' }, new ArrayBuffer(4)])

    FakeSocket.last.drop()
    expect(engine().send({ type: 'screen.clear' })).toBe(false)
    expect(() => engine().sendAudio(new ArrayBuffer(4))).not.toThrow()
  })

  it('reset 은 회차 상태만 비우고 연결 상태는 그대로 둔다', () => {
    const { state, engine } = connected()
    FakeSocket.last.emit(position(5, { transcript: '차를 끓일게' }), alert('adlib', T0))
    act(() => engine().reset())
    expect(state()).toMatchObject({
      connection: 'open', opens: 1, position: null, deviation: null, deviationLog: [], recognitionLog: [], lastMessageAt: null,
    })
  })

  it('관객 화면 주소는 엔진 주소의 /ws 를 /audience 로 바꾼 것이다', () => {
    expect(AUDIENCE_URL).toBe('ws://engine.test/audience')
  })
})


describe('전달만 멈춘 연결 (패킷만 사라지는 와이파이 끊김)', () => {
  afterEach(() => vi.restoreAllMocks())

  /** 1초마다 link.ping 을 보내는 엔진으로 sec 초 */
  const pinged = (sec: number) => {
    for (let i = 0; i < sec; i++) {
      wait(1000)
      FakeSocket.last.emit({ type: 'link.ping', t: Date.now() })
    }
  }

  it('link.ping 이 6초 넘게 안 오면 그 연결을 버리고 바로 새로 붙는다', () => {
    const { state } = connected()
    const old = FakeSocket.last
    pinged(3)
    wait(6900)
    expect(state().connection).toBe('open')
    wait(200)
    expect(FakeSocket.all).toHaveLength(2)
    expect(old.readyState).toBe(FakeSocket.CLOSED)
    expect(state().connection).toBe('connecting')
    FakeSocket.last.open()
    expect(state()).toMatchObject({ connection: 'open', opens: 2 })
    expect(FakeSocket.all.map((s) => s.hellos)).toEqual([1, 1]) // 연결마다 한 번 인사해야 신호가 온다
  })

  it('버린 연결이 뒤늦게 보내거나 닫혀도(4409) 새 연결은 그대로다', () => {
    const { state } = connected()
    const old = FakeSocket.last
    old.close = () => {} // 전달이 멈춰 닫기도 바로 안 끝남
    pinged(1)
    wait(7100)
    FakeSocket.last.open()
    old.emit(position(9))
    old.drop(4409)
    expect(state()).toMatchObject({ connection: 'open', position: null })
    wait(5000)
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('조용한 공연: 다른 메시지 없이 link.ping 만 와도 끊지 않는다. 몇 초 늦게 몰려와도 마찬가지다', () => {
    const { state } = connected()
    pinged(1800)
    for (let i = 0; i < 20; i++) {
      wait(5000)
      FakeSocket.last.emit(...[1, 2, 3, 4, 5].map((t) => ({ type: 'link.ping' as const, t })))
    }
    expect(FakeSocket.all).toHaveLength(1)
    expect(state().lastMessageAt).toBeNull() // '엔진 응답이 늦어요'는 회차 메시지로만 본다
  })

  it('link.ping 을 모르는 엔진이면 예전처럼 조용해도 끊지 않는다', () => {
    connected()
    FakeSocket.last.emit({ type: 'input.status', audio_level: 0.2, segment: 'dialogue' })
    wait(120_000)
    expect(FakeSocket.all).toHaveLength(1)
  })

  it('화면이 멈춰 있던 것(대화상자 · 잠자기)은 연결 탓으로 보지 않는다', () => {
    connected()
    pinged(1)
    const real = performance.now.bind(performance)
    vi.spyOn(performance, 'now').mockImplementation(() => real() + 30_000) // 30초 멈췄다 깨어나 시계부터 돎
    wait(1000)
    FakeSocket.last.emit({ type: 'link.ping', t: Date.now() }) // 쌓여 있던 메시지가 이어서 옴
    pinged(10)
    expect(FakeSocket.all).toHaveLength(1)
  })

  it('다시 붙는 연결이 8초 안에 안 열리면 버리고 다시 시도한다. 처음 붙을 때와 예전 엔진은 기다린다', () => {
    const { state } = connected()
    pinged(1)
    wait(7100)
    expect(FakeSocket.all).toHaveLength(2)
    wait(8000)
    expect(state().connection).toBe('closed')
    wait(1000)
    expect(FakeSocket.all).toHaveLength(3)
    FakeSocket.last.open()
    expect(state().connection).toBe('open')
  })

  it('공연 중에 link.ping 을 모르는 엔진으로 바뀌면 두 번만 다시 붙고 그 뒤로는 끊지 않는다', () => {
    connected()
    pinged(1)
    FakeSocket.last.drop()
    wait(1000)
    FakeSocket.last.open()
    wait(8000) // 7 ~ 8초에 버림
    FakeSocket.last.open()
    wait(8000)
    FakeSocket.last.open()
    const n = FakeSocket.all.length
    wait(120_000)
    expect(FakeSocket.all).toHaveLength(n)
  })

  it('다시 붙자마자 신호가 한 번도 안 와도 알아챈다', () => {
    connected()
    pinged(1)
    FakeSocket.last.drop()
    wait(1000)
    FakeSocket.last.open()
    wait(8000)
    expect(FakeSocket.all).toHaveLength(3)
  })

  it('처음 붙는 연결은 오래 걸려도 기다린다 (꺼져 있던 배포본이 켜지는 데 10초 넘게 걸림)', () => {
    renderHook(() => useEngine())
    wait(60_000)
    expect(FakeSocket.all).toHaveLength(1)
  })
})
