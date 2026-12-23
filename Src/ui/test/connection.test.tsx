// 와이파이가 끊겼을 때 화면 전체(App)가 하는 일: 예전 연결을 넘겨준 뒤, 이어 열기가 거절됐을 때, 끊긴 동안 누른 송출

import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import type { EngineError } from '../src/protocol'
import { FakeSocket } from './fakeSocket'
import { position, rememberShow } from './fixtures'

const T0 = 1_000_000

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const has = (name: string | RegExp) => screen.queryByRole('button', { name }) !== null
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const engine = () => FakeSocket.last
const starts = () => engine().sentOf('session.start')
const cues = () => engine().sentOf('cue.send').map((m) => m.cue_id)
const key = (code: string) => fireEvent.keyDown(document.body, { code })
const typeAdlib = (text: string) => {
  press('직접 쓰기')
  fireEvent.change(screen.getByRole('textbox'), { target: { value: text } })
}
/** 끊겼다 1초 뒤 다시 붙음 */
const reconnect = () => {
  engine().drop()
  wait(1000)
  engine().open()
}
/** 동시 회차 수가 차서 거절. 12/23 전 엔진은 busy 를 안 붙인다 */
const refused = (busy?: true): EngineError => ({
  type: 'engine.error',
  message: '지금 다른 사람이 쓰고 있습니다 (동시에 1회차까지). 잠시 뒤 다시 시작하세요',
  during: 'session.start',
  ...(busy && { busy }),
})
const alive = { type: 'input.status', audio_level: 0.3, segment: 'dialogue' } as const

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
  rememberShow()
  render(<App />)
  engine().open()
  press('시작')
})

describe('같은 화면이 회차를 넘겨받기', () => {
  it('처음 시작과 이어 열기에 같은 client_id 를 넣는다', () => {
    const first = starts()[0].client_id
    expect(first).toMatch(/^[0-9a-f-]{32,36}$/)
    engine().emit(position(4))
    reconnect()
    expect(starts()).toMatchObject([{ resume: true, resume_cue_id: 4, client_id: first }])
  })

  it("엔진이 4409 로 닫은 연결은 다시 붙지 않고 까닭을 보여 준다. '처음으로'를 누르면 새로 붙어 다시 시작할 수 있다", () => {
    engine().drop(4409)
    expect(screen.getByText(/다른 창에서 이 회차를 이어 받았어요/)).toBeTruthy()
    wait(120_000)
    expect(FakeSocket.all).toHaveLength(1)

    press('처음으로')
    expect(FakeSocket.all).toHaveLength(2)
    engine().open()
    expect(starts()).toEqual([]) // 끝낸 회차를 이어 열지 않음
    press('시작')
    expect(starts()).toHaveLength(1)
    expect(starts()[0].resume).toBeUndefined()
  })
})

describe('이어 열기가 동시 회차로 거절되면', () => {
  const banner = () => screen.queryByText(/회차를 다시 잇는 중/, { selector: '.pp-banner' })

  it.each([['지금 엔진 (busy)', true as const], ['예전 엔진 (문구만)', undefined]])('%s: 3초마다 다시 보내고, 열리면 배너가 내려간다', (_, busy) => {
    engine().emit(position(4))
    reconnect()
    engine().emit(refused(busy))
    expect(banner()).toBeTruthy()
    expect(has('처음으로')).toBe(false)
    wait(2999)
    expect(starts()).toHaveLength(1)
    wait(1)
    expect(starts()).toHaveLength(2)
    expect(starts()[1]).toMatchObject({ resume: true, resume_cue_id: 4 })
    engine().emit(refused(busy))
    wait(3000)
    expect(starts()).toHaveLength(3)

    engine().emit(alive)
    expect(banner()).toBeNull()
    wait(10_000)
    expect(starts()).toHaveLength(3)
  })

  it('60초가 지나도 안 열리면 그만두고 오류를 보여 준다', () => {
    reconnect()
    for (let sec = 0; sec < 60; sec += 3) {
      engine().emit(refused(true))
      expect(banner()).toBeTruthy()
      wait(3000)
    }
    engine().emit(refused(true))
    expect(banner()).toBeNull()
    expect(screen.getByText(/다른 사람이 쓰고 있습니다/, { selector: '.pp-banner' })).toBeTruthy()
    const n = starts().length
    wait(30_000)
    expect(starts()).toHaveLength(n)
  })

  it('처음 시작이 거절되면 다시 보내지 않고 바로 알린다', () => {
    engine().emit(refused(true))
    expect(banner()).toBeNull()
    expect(has('처음으로')).toBe(true)
    wait(30_000)
    expect(starts()).toHaveLength(1)
  })

  it("시작이 거절된 뒤 '처음으로'는 session.end 를 보내지 않는다 (쓰고 있던 사람의 관객 화면이 '끝'이 되지 않게)", () => {
    engine().emit(refused(true))
    press('처음으로')
    expect(engine().sentOf('session.end')).toEqual([])
    expect(has('시작')).toBe(true)
  })

  it('이어 열기가 끝내 거절된 뒤에도 보내지 않지만, 시간 제한으로 멈춘 회차는 보낸다', () => {
    reconnect()
    engine().emit(refused())
    wait(60_000)
    engine().emit(refused())
    press('처음으로')
    expect(engine().sentOf('session.end')).toEqual([])

    press('시작')
    engine().emit({ type: 'engine.error', message: '10분까지 쓸 수 있어 멈췄습니다', during: 'limit' })
    press('처음으로')
    expect(engine().sentOf('session.end')).toHaveLength(1)
  })

  it('다시 잇는 중에 회차를 끝내면 그만둔다', () => {
    reconnect()
    engine().emit(refused(true))
    press('회차 종료')
    wait(600)
    press('정말 종료?')
    wait(30_000)
    expect(starts()).toHaveLength(1)
    expect(has('시작')).toBe(true)
  })
})

describe('끊긴 동안 누른 송출', () => {
  it('팝업: 쓴 글을 그대로 두고 알린다. 다시 붙어도 저절로 보내지 않고, 한 번 더 누르면 나간다', () => {
    engine().emit(position(4))
    typeAdlib('찻잔이 또 깨졌네')
    engine().drop()
    expect(screen.getByText(/자막 송출도 멈췄어요/)).toBeTruthy()
    press(/^송출/)
    expect(screen.getByText(/연결이 끊겨 송출되지 않았어요/)).toBeTruthy()
    expect(screen.getByRole<HTMLTextAreaElement>('textbox').value).toBe('찻잔이 또 깨졌네')
    expect(screen.queryByText('방금 보낸 자막')).toBeNull()
    expect(localStorage.getItem('helper.adlibLog')).toBeNull()

    wait(1000)
    engine().open()
    engine().emit(alive)
    wait(5000)
    expect(engine().sentOf('subtitle.send')).toEqual([])
    press(/^송출/)
    expect(engine().sentOf('subtitle.send')).toHaveLength(1)
    expect(screen.queryByText(/송출되지 않았어요/)).toBeNull()
    expect(screen.getByText('방금 보낸 자막')).toBeTruthy()
  })

  it('팀 화면: ↓ 를 눌러도 다음 줄로 넘어가지 않고 송출됨이 안 붙는다. 다시 붙은 뒤 ↓ 는 같은 줄을 보낸다', () => {
    press('팀 화면')
    key('ArrowDown')
    expect(cues()).toEqual([1])
    const marked = () => screen.queryAllByText('송출됨', { selector: '.tag-sent' }).length
    expect(marked()).toBe(1)

    engine().drop()
    key('ArrowDown')
    key('ArrowDown')
    expect(marked()).toBe(1)
    expect(screen.getByText(/연결이 끊겨 송출되지 않았습니다 · #2 /)).toBeTruthy()

    wait(1000)
    engine().open()
    engine().emit(alive)
    expect(cues()).toEqual([])
    key('ArrowDown')
    expect(cues()).toEqual([2])
    expect(screen.queryByText(/송출되지 않았습니다/)).toBeNull()
  })

  it('팀 화면: 관객 화면 비우기도 못 나갔으면 비운 것으로 보이지 않는다', () => {
    press('팀 화면')
    key('ArrowDown')
    engine().drop()
    press('관객 화면 비우기')
    expect(screen.getByText(/송출되지 않았습니다 · 관객 화면 비우기/)).toBeTruthy()
    expect(screen.queryByText(/꺼진 화면/)).toBeNull()
  })

  it('붙었지만 회차를 다시 잇는 중이면 못 보낸 것으로 다룬다', () => {
    press('팀 화면')
    reconnect()
    engine().emit(refused(true))
    key('ArrowDown')
    expect(cues()).toEqual([])
    expect(screen.getByText(/송출되지 않았습니다/)).toBeTruthy()
  })
})
