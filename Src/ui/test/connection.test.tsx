// 와이파이가 끊겼을 때 화면 전체(App)가 하는 일: 예전 연결을 넘겨준 뒤, 이어 열기가 거절됐을 때, 끊긴 동안 누른 송출

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import type { EngineError, SendAck } from '../src/protocol'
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
    engine().emit({ type: 'link.ping', t: 20 })
    expect(engine().sent).toEqual([]) // 끝낸 회차를 이어 열지도, 이어 받은 창의 회차를 끝내지도 않음
    press('시작')
    expect(starts()).toHaveLength(1)
    expect(starts()[0].resume).toBeUndefined()
  })
})

describe('회차 중에 같은 탭에서 다른 주소로 감', () => {
  const leave = () => act(() => void window.dispatchEvent(new Event('pagehide')))

  it('떠날 때 연결을 닫아 자리를 비우고, 뒤로 오면 다시 붙어 한 번만 이어 연다', () => {
    engine().emit(position(4))
    leave()
    expect(engine().readyState).toBe(FakeSocket.CLOSED)
    wait(1000) // 재워 둔 페이지가 깨어남
    expect(FakeSocket.all).toHaveLength(2)
    engine().open()
    wait(20_000)
    expect(starts()).toMatchObject([{ resume: true, resume_cue_id: 4 }])
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('탭을 숨기거나 최소화하는 것, 같이 보기 창을 닫는 것으로는 닫지 않는다', () => {
    const frame = document.body.appendChild(document.createElement('iframe'))
    const popout = frame.contentWindow!
    popout.close = () => {}
    vi.spyOn(window, 'open').mockReturnValue(popout)
    press('같이 보기')
    act(() => void popout.dispatchEvent(new Event('pagehide')))
    act(() => void document.dispatchEvent(new Event('visibilitychange')))
    expect([engine().readyState, FakeSocket.all.length]).toEqual([FakeSocket.OPEN, 1])
    frame.remove()
  })

  it('다른 창에 회차를 넘겨준 뒤(4409)에는 떠났다 와도 다시 붙지 않는다', () => {
    engine().drop(4409)
    leave()
    wait(120_000)
    expect(FakeSocket.all).toHaveLength(1)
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

  it("팀 화면: 끊겨서 못 보낸 줄은 다시 붙은 뒤 알림의 '다시 보내기'로도 보낸다", () => {
    press('팀 화면')
    engine().drop()
    key('ArrowDown')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: '다시 보내기' }).disabled).toBe(true)
    wait(1000)
    engine().open()
    engine().emit(alive)
    expect(cues()).toEqual([])
    press('다시 보내기')
    expect(cues()).toEqual([1])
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


// link.ping 을 보내는 엔진은 송출마다 답(send.ack)도 한다. 답이 오기 전에는 '송출됨'으로 굳히지 않는다
describe('송출이 실제로 나갔는지', () => {
  const ping = (t: number) => engine().emit({ type: 'link.ping', t })
  const ack = (n: number, why?: SendAck['why']) => engine().emit({ type: 'send.ack', n, sent: why === undefined, ...(why && { why }) })
  const tags = () => screen.queryAllByText(/./, { selector: '.tag-sent' }).map((e) => e.textContent)
  const lastCue = () => engine().sentOf('cue.send').at(-1)
  const lastSubtitle = () => engine().sentOf('subtitle.send').at(-1)
  const preview = () => document.querySelector('.phone-screen')?.textContent
  const card = () => document.querySelector('.pp-last')?.textContent
  const logged = () => (JSON.parse(localStorage.getItem('helper.adlibLog') ?? '[]') as { adlib: string }[]).map((e) => e.adlib)

  it('번호와 마지막으로 받은 신호 값을 붙여 보내고, 답이 와야 송출됨으로 바뀐다', () => {
    ping(5000)
    ping(6000)
    press('팀 화면')
    key('ArrowDown')
    expect(lastCue()).toEqual({ type: 'cue.send', cue_id: 1, auto: false, n: expect.any(Number), seen: 6000 })
    expect(tags()).toEqual(['보내는 중'])
    expect(preview()).toBe('…')
    ack(lastCue()?.n ?? 0)
    expect(tags()).toEqual(['송출됨'])
    expect(preview()).toBe('곧 시작합니다')
    key('ArrowDown')
    expect(lastCue()?.cue_id).toBe(2)
    expect(lastCue()?.n).toBeGreaterThan(engine().sentOf('cue.send')[0].n ?? Infinity)
  })

  it('답할 줄 모르는 엔진이면 예전처럼 아무것도 안 붙이고 보내자마자 송출됨으로 본다', () => {
    press('팀 화면')
    key('ArrowDown')
    expect(lastCue()).toEqual({ type: 'cue.send', cue_id: 1, auto: false })
    expect(tags()).toEqual(['송출됨'])
    wait(10_000)
    expect(tags()).toEqual(['송출됨'])
  })

  it("답이 2초 안에 안 오면 '안 나갔을 수 있음'. ↓ 는 같은 줄을 다시 보내고, 답이 늦게라도 오면 송출됨", () => {
    ping(5000)
    press('팀 화면')
    key('ArrowDown')
    wait(1900)
    expect(tags()).toEqual(['보내는 중'])
    wait(200)
    expect(tags()).toEqual(['안 나갔을 수 있음'])
    expect(screen.getByText(/안 나갔을 수 있습니다 · #1 /)).toBeTruthy()
    key('ArrowDown')
    expect(cues()).toEqual([1, 1])
    wait(2100)
    ack(lastCue()?.n ?? 0)
    expect(tags()).toEqual(['송출됨'])
    expect(screen.queryByText(/안 나갔을 수 있습니다/)).toBeNull()
  })

  it('엔진이 안 내보냈다고 답하면 까닭을 보여 준다', () => {
    ping(5000)
    press('팀 화면')
    key('ArrowDown')
    ack(lastCue()?.n ?? 0, 'late')
    expect(tags()).toEqual(['안 나감'])
    expect(screen.getByText(/송출되지 않았습니다 \(늦게 닿음\) · #1 /)).toBeTruthy()
    press('관객 화면 비우기')
    const clear = engine().sentOf('screen.clear')[0]
    expect(screen.queryByText(/꺼진 화면/)).toBeNull()
    ack(clear.n ?? 0)
    expect(screen.getByText(/꺼진 화면/)).toBeTruthy()
  })

  it("팀 화면 위 알림의 '다시 보내기'는 안 나갔을 수 있는 그것을 다시 보낸다 (줄, 화면 비우기, 임시 자막)", () => {
    ping(5000)
    press('팀 화면')
    key('Space')
    key('ArrowDown')
    wait(2100)
    press('다시 보내기')
    expect(cues()).toEqual([1, 1])
    press('관객 화면 비우기')
    wait(2100)
    press('다시 보내기')
    expect(engine().sentOf('screen.clear')).toHaveLength(2)
    press('열기')
    const box = screen.getByPlaceholderText('자막을 직접 입력')
    fireEvent.change(box, { target: { value: '잠깐만요' } })
    fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true })
    wait(2100)
    fireEvent.click(screen.getAllByRole('button', { name: '다시 보내기' })[0])
    expect(engine().sentOf('subtitle.send').map((m) => m.text)).toEqual(['잠깐만요', '잠깐만요'])
  })

  it("팝업: 답이 없으면 '다시 보내기'가 생기고, 누르면 그 말을 다시 보낸다. 기록에는 나간 것만 남는다", () => {
    ping(5000)
    engine().emit(position(4))
    typeAdlib('찻잔이 또 깨졌네')
    press(/^송출/)
    expect(card()).toContain('보내는 중')
    expect(has('다시 보내기')).toBe(false)
    wait(2100)
    expect(card()).toContain('안 나갔을 수 있어요')
    expect(logged()).toEqual([])

    ping(9000)
    const first = lastSubtitle()
    press('다시 보내기')
    expect(engine().sentOf('subtitle.send')).toHaveLength(2)
    expect(lastSubtitle()).toEqual({ ...first, seen: 9000 })
    expect(card()).toContain('보내는 중')
    ack(first?.n ?? 0)
    expect(card()).toContain('방금 보낸 자막')
    expect(logged()).toEqual(['찻잔이 또 깨졌네'])
  })

  it('답이 오기 전에 끊기면 바로 안 나갔을 수 있다고 알리고, 다시 붙어도 저절로 보내지 않는다', () => {
    ping(5000)
    typeAdlib('찻잔이 또 깨졌네')
    press(/^송출/)
    engine().drop()
    expect(card()).toContain('안 나갔을 수 있어요')
    expect(screen.getByRole<HTMLButtonElement>('button', { name: '다시 보내기' }).disabled).toBe(true)
    wait(1000)
    engine().open()
    ping(20)
    wait(5000)
    expect(engine().sentOf('subtitle.send')).toEqual([])
    press('다시 보내기')
    expect(lastSubtitle()).toMatchObject({ text: '찻잔이 또 깨졌네', seen: 20 })
  })

  it('다시 보낸 애드리브가 그 뒤에 보낸 줄보다 나중에 나갔으면 미리보기도 애드리브다', () => {
    ping(5000)
    typeAdlib('찻잔이 또 깨졌네')
    press(/^송출/)
    const n = lastSubtitle()?.n ?? 0
    wait(2100)
    press('팀 화면')
    key('ArrowDown')
    ack(lastCue()?.n ?? 0)
    expect(preview()).toBe('곧 시작합니다')
    press('팝업 화면')
    press('다시 보내기')
    ack(n)
    expect(preview()).toBe('찻잔이 또 깨졌네')
  })

  it("자동: 멈춘 동안에는 안 나갔을 수 있는 줄을 저절로 다시 보내지 않고 알린다. 누르면 보내고, 다음 줄부터는 저절로 이어 간다", () => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    expect(cues()).toEqual([2])
    wait(4000)
    expect(cues()).toEqual([2])
    press('안 나갔을 수 있어요 · 다시 보내기')
    expect(cues()).toEqual([2, 2])
    wait(2100)
    engine().emit(position(3))
    expect(cues()).toEqual([2, 2, 3])
    ack(lastCue()?.n ?? 0)
    expect(has('안 나갔을 수 있어요 · 다시 보내기')).toBe(false)
  })

  it('자동: 멈췄다 풀렸는데 아직 그 줄이면 저절로 다시 보내고, 이미 다음 줄이면 다음 줄만 보낸다', () => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    wait(5000)
    ack(lastCue()?.n ?? 0, 'late')
    expect(cues()).toEqual([2])
    wait(10)
    engine().emit(alive)
    expect(cues()).toEqual([2, 2])
    ack(lastCue()?.n ?? 0)
    wait(3000)
    engine().emit(alive)
    expect(cues()).toEqual([2, 2])

    engine().emit(position(3))
    wait(2100)
    engine().emit(position(4))
    expect(cues()).toEqual([2, 2, 3, 4])
  })

  it.each([0, 2100])('자동: 새로 붙은 뒤에는 무엇이 들려도 못 나간 줄을 저절로 보내지 않고, 누르면 보낸다 (보내고 %i ms 뒤에 끊김)', (ms) => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    wait(ms)
    reconnect()
    ping(20)
    engine().emit(position(2, { confidence: 1 }), alive)
    wait(1000)
    engine().emit(alive)
    expect(cues()).toEqual([])
    expect(has('안 나갔을 수 있어요 · 다시 보내기')).toBe(true)
    engine().emit(position(2, { confidence: 1, transcript: '어머 고양이가 지나가네' }))
    wait(1000)
    engine().emit(alive)
    expect(cues()).toEqual([])
    press('안 나갔을 수 있어요 · 다시 보내기')
    expect(cues()).toEqual([2])
  })

  it.each([
    [6, '세 줄 앞이면 저절로 보낸다', [6]],
    [7, '네 줄 앞이면 멈추고, 누르면 이어 간다', []],
  ])('자동: 못 나간 줄(3번)이 있어도 큰 이동은 그 줄부터 잰다. %i번이 들리면: %s', (id, _, sent) => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    ack(lastCue()?.n ?? 0)
    engine().emit(position(3))
    reconnect()
    ping(20)
    engine().emit(position(id))
    expect(cues()).toEqual(sent)
    expect(has('지금 줄부터 이어가기')).toBe(sent.length === 0)
    if (sent.length === 0) press('지금 줄부터 이어가기')
    expect(cues()).toEqual([id])
  })

  it('자동: 새로 붙은 뒤 배우가 이미 다음 줄이면 못 나간 줄은 보내지 않는다', () => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    reconnect()
    ping(20)
    engine().emit(position(2, { confidence: 1 }), position(3, { transcript: '창문을 닫을까' }))
    expect(cues()).toEqual([3])
  })

  it('자동: 수동이거나, 불확실하거나, 송출 프로그램 고장이면 저절로 다시 보내지 않는다. 네 번까지만 보낸다', () => {
    ping(5000)
    press('자동')
    engine().emit(position(2))
    ack(lastCue()?.n ?? 0, 'channel')
    wait(10)
    engine().emit(alive)
    expect(cues()).toEqual([2])

    engine().emit(position(3))
    press('수동')
    wait(2100)
    engine().emit(alive)
    expect(cues()).toEqual([2, 3])
    engine().emit(position(3, { confidence: 0.5 }))
    press('자동')
    expect(cues()).toEqual([2, 3])
    for (let i = 0; i < 8; i++) {
      engine().emit(position(3))
      wait(2100)
    }
    expect(cues()).toEqual([2, 3, 3, 3, 3])
  })
})

describe("'엔진 응답이 늦어요'", () => {
  const banner = () => screen.queryByText(/엔진 응답이 늦어요/)?.textContent
  it('못 나간 애드리브가 있으면 할 일도 알려 준다', () => {
    engine().emit(alive, { type: 'link.ping', t: 5000 })
    wait(5500)
    expect(banner()).toBe('엔진 응답이 늦어요. 와이파이가 느릴 수 있어요')
    engine().emit(alive, { type: 'link.ping', t: 10_500 })
    expect(banner()).toBeUndefined()
    typeAdlib('찻잔이 또 깨졌네')
    press(/^송출/)
    wait(5500)
    expect(banner()).toBe('엔진 응답이 늦어요. 와이파이가 느릴 수 있어요. 이 안내가 사라지면 다시 보내기를 눌러 주세요')
  })

  it('시간 제한으로 멈춘 뒤에는 띄우지 않는다', () => {
    engine().emit(alive, { type: 'engine.error', message: '한 회차는 10분까지 쓸 수 있어 멈췄습니다', during: 'limit' })
    wait(8000)
    expect(banner()).toBeUndefined()
    expect(screen.getAllByText(/10분까지/)).not.toHaveLength(0)
  })
})

describe('이어 열기가 보내는 공연 이름과 대본', () => {
  // 엔진은 이것이 처음과 다르면 다른 공연으로 보고 처음부터 연다. 같은 공연인데 다르게 가면 시간 제한으로 멈춘 회차의 음성인식이 다시 켜진다
  const show = () => starts().map(({ show_id, cue_file, cue_csv, input }) => ({ show_id, cue_file, cue_csv, input }))

  it.each(['mic', 'text'])('처음 시작과 글자까지 같다. 몇 번을 다시 붙어도 (%s)', (input) => {
    cleanup() // 시작 화면부터 다시
    // 엑셀이 저장한 것처럼 BOM · CRLF · 따옴표가 있고 이름에 빈칸이 둘 있는 것
    const csv = '\uFEFFid,order,type,speaker,text\r\n1,1,dialogue,하나,"오늘은, ""바람""이 많이 부네 "\r\n\r\n2,2,dialogue,두리,창문을 닫을까 🎭\r\n'
    localStorage.setItem('helper.start', JSON.stringify({ name: ' 시험  공연 ', cueFile: '대본 (1).csv', csv, input }))
    render(<App />)
    engine().open()
    press('시작')
    const first = show()
    expect(first).toEqual([{ show_id: '시험  공연', cue_file: '대본 (1).csv', cue_csv: csv, input }])
    for (let k = 0; k < 3; k++) {
      engine().emit(position(1 + (k % 2)))
      reconnect()
      expect(starts()[0].resume).toBe(true)
      expect(show()).toEqual(first)
    }
  })

  it('시작 화면에서 다른 대본을 골라만 두고 다시 붙으면 아무 회차도 열지 않는다', () => {
    press('회차 종료')
    wait(600)
    press('정말 종료?')
    fireEvent.change(screen.getByLabelText('공연 이름'), { target: { value: '다른 공연' } })
    reconnect()
    engine().emit({ type: 'link.ping', t: 20 })
    expect(starts()).toEqual([])
    press('시작')
    expect(starts()).toMatchObject([{ show_id: '다른 공연' }])
    expect(starts()[0].resume).toBeUndefined()
  })

  it('멈춘 공연을 끝내고 새로 시작한 것이 안 닿은 채 다시 붙으면 새 공연을 위치 없이 이어 연다. 엔진이 처음부터 열어도 화면이 어긋나지 않는다', () => {
    engine().emit(position(4), { type: 'engine.error', message: '한 회차는 180분까지 쓸 수 있어 음성인식을 멈췄습니다', during: 'limit' })
    press('처음으로')
    fireEvent.change(screen.getByLabelText('공연 이름'), { target: { value: '다른 공연' } })
    press('시작')
    reconnect()
    expect(starts()).toMatchObject([{ show_id: '다른 공연', resume: true, resume_cue_id: null }])
    engine().emit(alive, position(2))
    expect(document.querySelector('.pp-banner.warn')).toBeNull()
    press('팀 화면')
    expect(document.querySelectorAll('.tag-sent')).toHaveLength(0)
    key('Space')
    expect(cues()).toEqual([2])
  })
})

describe('시간 제한으로 멈춘 뒤 끊겼다 다시 붙음', () => {
  const banner = () => document.querySelector('.pp-banner.warn')?.textContent
  beforeEach(() => {
    engine().emit(position(4), { type: 'engine.error', message: '한 회차는 180분까지 쓸 수 있어 음성인식을 멈췄습니다', during: 'limit' })
  })

  it('회차를 다시 열지 않고, 인사에 같은 client_id 를 넣어 엔진이 알아보게 한다 (연결마다 한 번)', () => {
    const id = starts()[0].client_id
    reconnect()
    wait(1000)
    engine().emit({ type: 'link.ping', t: 1000 })
    for (let t = 2000; t < 60_000; t += 1000) {
      wait(1000)
      engine().emit({ type: 'link.ping', t })
    }
    expect(FakeSocket.all).toHaveLength(2)
    expect([engine().greetedAs, engine().hellos, engine().sent]).toEqual([id, 1, []])
  })

  it('손으로 쓴 자막과 다음 줄(↓)이 새 연결로 나간다', () => {
    reconnect()
    typeAdlib('찻잔이 또 깨졌네')
    press(/^송출/)
    expect(engine().sentOf('subtitle.send').map((m) => m.text)).toEqual([expect.stringContaining('찻잔이 또 깨졌네')])
    press('팀 화면')
    key('Space')
    expect(cues()).toEqual([4])
  })

  it('두 화면 모두 음성인식이 멈췄다고 보여 준다. 누를 수 없고, 시간이 지나도 엔진 응답 없음으로 바뀌지 않는다', () => {
    const button = () => screen.getByRole<HTMLButtonElement>('button', { name: /^음성인식/ })
    expect([button().textContent, button().disabled, button().className]).toEqual(['음성인식 멈춤', true, 'pp-listen off'])
    press('자동')
    expect(has('지금 줄부터 이어가기')).toBe(false) // 저절로 이어 가지 않으므로 그렇게 적지 않는다
    expect(screen.getByRole('button', { name: '지금 줄 보내기' }).title).toBe('음성인식이 멈춰서 저절로 넘어가지 않아요. 누르면 지금 줄이 한 번 나갑니다')
    press('지금 줄 보내기') // 멈춘 뒤에도 아직 안 보낸 지금 줄은 보낼 수 있다
    engine().emit({ type: 'send.ack', n: engine().sentOf('cue.send')[0].n!, sent: true })
    expect(document.querySelector('.pp-mode-note')?.textContent).toBe('멈춤 · 음성인식 멈춤')
    press('팀 화면')
    for (let k = 0; k < 10; k++) {
      wait(1000)
      engine().emit({ type: 'link.ping', t: k * 1000 })
    }
    expect(document.querySelector('.card-title')?.textContent).toBe('음성인식 멈춤')
    expect(document.querySelector('.status .badge')?.textContent).toBe('음성인식 멈춤')
    expect(button().disabled).toBe(true)
  })

  /** 대본 목록에서 줄을 눌러 옮김. 화면은 엔진이 돌려준 위치로만 옮긴다 */
  const moveTo = (id: number) => {
    fireEvent.click(document.querySelectorAll('[title="누르면 여기로 위치 맞추기"]')[id - 1])
    expect(engine().sentOf('position.set').at(-1)).toEqual({ type: 'position.set', cue_id: id })
    engine().emit(position(id, { confidence: 1, transcript: '' }))
  }

  it('팀 화면에서 옮긴 줄부터 Space · ↓ 로 나간다. 끊겼다 다시 붙어도 옮긴 자리 그대로다', () => {
    press('팀 화면')
    moveTo(9)
    reconnect()
    expect(starts()).toEqual([])
    key('Space')
    expect(cues()).toEqual([9]) // 가사는 묶음 첫 줄
    key('ArrowDown')
    expect(cues()).toEqual([9, 12])
  })

  it('자동이어도 옮긴 줄을 저절로 보내지 않는다. 버튼으로는 보낸다', () => {
    press('팀 화면')
    key('Space')
    key('KeyA')
    moveTo(5)
    moveTo(6)
    wait(3000)
    expect(cues()).toEqual([4])
    press('팝업 화면')
    press('지금 줄 보내기')
    expect(cues()).toEqual([4, 6])
  })

  it('그사이 다른 사람이 회차를 열어 못 보내게 되면 안내를 바꾼다', () => {
    /** 두 화면(둘 다 켜져 있음)에 그 말이 몇 번 보이는지 */
    const shown = (text: string) => document.body.textContent!.split(text).length - 1
    press('팀 화면')
    engine().emit({ type: 'link.ping', t: 1000 }) // 송출에 답하는 엔진
    expect([shown('음성인식을 멈췄습니다'), shown('자막을 보낼 수 없습니다')]).toEqual([2, 0])
    key('Space')
    engine().emit({ type: 'send.ack', n: engine().sentOf('cue.send')[0].n!, sent: false, why: 'no-session' })
    expect([shown('음성인식을 멈췄습니다'), shown('자막을 보낼 수 없습니다')]).toEqual([0, 2])
  })

  it('음성인식 오류(recognize)는 다시 들을 수 있어 그대로 둔다', () => {
    press('처음으로')
    press('시작')
    engine().emit({ type: 'engine.error', message: '요청이 3번 연달아 실패했습니다', during: 'recognize' })
    expect(has('음성인식 멈추기')).toBe(true)
    expect(document.querySelector('.pp-listen.on')).not.toBeNull()
  })

  it('끊긴 동안의 안내에 이어서 따라간다는 말을 넣지 않는다', () => {
    engine().drop()
    expect(banner()).toBe('엔진과 연결이 끊겼어요. 자막 송출도 멈췄어요. 와이파이를 확인해 주세요')
  })
})

describe('팀 화면의 알림 보류 카드', () => {
  const title = () => document.querySelector('.card-title')?.textContent

  it('끊김 · 다시 잇는 중 · 다른 창이 이어 받음을 가려서 보여 준다', () => {
    press('팀 화면')
    engine().drop()
    expect(title()).toBe('엔진 연결 끊김')
    wait(1000)
    engine().open()
    engine().emit(refused(true))
    expect(title()).toBe('회차를 다시 잇는 중')
    engine().drop(4409)
    expect(title()).toBe('다른 창이 이어 받음')
  })
})


describe("끊긴 동안 누른 '회차 종료'", () => {
  const ends = () => engine().sentOf('session.end')
  const ping = (t: number) => engine().emit({ type: 'link.ping', t })
  const endShow = () => {
    press('회차 종료')
    wait(600)
    press('정말 종료?')
  }

  it('다시 붙으면 그때 보낸다. 엔진이 답할 때까지 연결마다 한 번씩만', () => {
    ping(5000)
    engine().drop()
    endShow()
    expect(has('시작')).toBe(true)
    wait(1000)
    engine().open()
    expect(ends()).toEqual([])
    ping(20)
    ping(1020)
    const [end] = ends()
    expect(ends()).toEqual([{ type: 'session.end', show_id: '시험 공연', client_id: expect.any(String), n: expect.any(Number) }])
    expect(starts()).toEqual([])

    reconnect() // 답을 받기 전에 또 끊김
    ping(20)
    expect(ends()).toEqual([end])
    engine().emit({ type: 'send.ack', n: end.n ?? 0, sent: true })
    reconnect()
    ping(20)
    expect(ends()).toEqual([])
  })

  it('보냈는데 답이 오기 전에 끊겨도 다시 보낸다', () => {
    ping(5000)
    endShow()
    expect(ends()).toHaveLength(1)
    reconnect()
    ping(20)
    expect(ends()).toHaveLength(1)
  })

  it('다시 붙은 엔진이 link.ping 을 모르면 보내지 않는다 (예전 엔진은 다른 사람의 관객 화면을 끝낼 수 있음)', () => {
    engine().drop()
    endShow()
    wait(1000)
    engine().open()
    engine().emit(alive)
    wait(10_000)
    expect(ends()).toEqual([])
  })

  it('그사이 새 회차를 시작했으면 지난 회차의 종료는 보내지 않는다', () => {
    ping(5000)
    engine().drop()
    endShow()
    wait(1000)
    engine().open()
    press('시작')
    ping(20)
    expect(ends()).toEqual([])
  })
})
