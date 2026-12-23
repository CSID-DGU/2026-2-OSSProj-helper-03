// 회차 하나를 화면 전체(App)로: 팝업의 자동 넘기기 이어가기, 끊겼다 다시 붙기, 두 화면이 같이 쓰는 것

import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { CLIENT_ID } from '../src/useEngine'
import { FakeSocket } from './fakeSocket'
import { alert, position, rememberShow } from './fixtures'

const T0 = 1_000_000

const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))
/** 회차 종료는 한 번 더 눌러야 끝난다 */
const endShow = () => {
  press('회차 종료')
  wait(600)
  press('정말 종료?')
}
const has = (name: string | RegExp) => screen.queryByRole('button', { name }) !== null
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const engine = () => FakeSocket.last
const cues = () => engine().sentOf('cue.send').map((m) => [m.cue_id, m.auto])
/** 끊겼다 1초 뒤 다시 붙음 */
const reconnect = () => {
  engine().drop()
  wait(1000)
  engine().open()
}

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
  rememberShow()
  render(<App />)
  engine().open()
  press('시작')
})

describe('팝업에서 자동 넘기기', () => {
  it("공연 중간에 켜면 멈추고, '지금 줄부터 이어가기'를 누르면 지금 줄부터 이어 간다", () => {
    engine().emit(position(6))
    press('자동')
    expect(cues()).toEqual([])
    expect(screen.queryByText(/^멈춤/)).toBeNull() // 까닭 대신 버튼

    press('지금 줄부터 이어가기')
    expect(cues()).toEqual([[6, false]])
    expect(has('지금 줄부터 이어가기')).toBe(false)
    expect(screen.getByText('말하는 줄을 따라 나가요')).toBeTruthy()

    engine().emit(position(7))
    expect(cues()).toEqual([[6, false], [7, true]])
  })

  it('인터넷이 끊긴 사이 여러 줄이 지나가도 이어갈 수 있다', () => {
    engine().emit(position(2))
    press('자동')
    expect(cues()).toEqual([[2, true]])
    reconnect()
    engine().emit(position(7))
    expect(cues()).toEqual([])
    press('지금 줄부터 이어가기')
    engine().emit(position(9))
    expect(cues()).toEqual([[7, false], [9, true]])
  })

  it('다른 까닭으로 멈추면 까닭만 보여 준다. 수동이면 아무것도 없다', () => {
    engine().emit(position(2), alert('adlib', T0))
    press('자동')
    expect(screen.getByText('멈춤 · 이탈 중')).toBeTruthy()
    expect(has('지금 줄부터 이어가기')).toBe(false)
    press('수동')
    expect(screen.queryByText(/^멈춤/)).toBeNull()
  })

  it('팝업을 보는 동안 숨은 팀 화면의 단축키는 꺼져 있고, 팀 화면에서는 켜진다', () => {
    engine().emit(position(3))
    fireEvent.keyDown(document.body, { code: 'Space' })
    fireEvent.keyDown(document.body, { code: 'KeyA' })
    expect(cues()).toEqual([])
    press('팀 화면')
    fireEvent.keyDown(document.body, { code: 'Space' })
    expect(cues()).toEqual([[3, false]])
  })

  it('팝업에서 켠 자동은 팀 화면에 다녀와도 그대로고, 회차를 새로 시작하면 수동이다', () => {
    press('자동')
    press('팀 화면')
    expect(has('자막 넘기기 자동')).toBe(true)
    press('팝업 화면')
    expect(screen.getByRole('button', { name: '자동' }).getAttribute('aria-pressed')).toBe('true')
    endShow()
    press('시작')
    expect(screen.getByRole('button', { name: '자동' }).getAttribute('aria-pressed')).toBe('false')
  })
})

it('팀 화면에서 끝내도 다음 회차는 팝업 화면으로 시작한다', () => {
  press('팀 화면')
  expect(document.documentElement.dataset.theme).toBe('dark')
  endShow()
  press('시작')
  expect(document.documentElement.dataset.theme).toBe('light')
  expect(has('팀 화면')).toBe(true)
})

it('회차 중에 새로 고침 · 창 닫기를 누르면 브라우저가 한 번 물어본다. 회차 밖에서는 묻지 않는다', () => {
  const leaves = () => window.dispatchEvent(new Event('beforeunload', { cancelable: true })) // 막으면 false
  expect(leaves()).toBe(false)
  endShow()
  expect(leaves()).toBe(true)
})

describe('회차 종료', () => {
  const ended = () => engine().sentOf('session.end').length
  /** 마우스로 누름 (detail = 몇 번째 연달아 누른 것인지. 키보드로 누르면 0) */
  const click = (name: string, detail = 1) => fireEvent.click(screen.getByRole('button', { name }), { detail })

  it.each(['팝업 화면', '팀 화면'])('%s: 한 번으로는 안 끝나고, 한 번 더 눌러야 끝난다', (view) => {
    if (view === '팀 화면') press('팀 화면')
    click('회차 종료')
    wait(600)
    expect(ended()).toBe(0)
    click('정말 종료?')
    expect(ended()).toBe(1)
    expect(has('시작')).toBe(true)
  })

  it('실수로 두 번 연달아 눌러도 안 끝나고, 초점도 남지 않는다', () => {
    click('회차 종료')
    wait(200)
    act(() => screen.getByRole('button', { name: '정말 종료?' }).focus()) // 브라우저는 누를 때마다 초점을 준다
    click('정말 종료?', 2)
    expect(ended()).toBe(0)
    expect(has('정말 종료?')).toBe(true)
    expect(document.activeElement).toBe(document.body)
  })

  it('네 번, 다섯 번 연달아 눌러도 안 끝난다. 멈췄다가 한 번 더 눌러야 끝난다', () => {
    click('회차 종료')
    for (let i = 2; i <= 8; i++) {
      wait(200)
      click('정말 종료?', i)
    }
    expect(ended()).toBe(0)
    wait(500)
    click('정말 종료?')
    expect(ended()).toBe(1)
  })

  it('4초 안에 다시 안 누르면 처음으로 돌아간다', () => {
    click('회차 종료')
    wait(4000)
    expect(has('회차 종료')).toBe(true)
    click('회차 종료')
    wait(600)
    expect(ended()).toBe(0)
  })

  it('마우스로 누르면 초점을 빼서, 뒤이어 친 Enter · Space 가 종료를 누르지 않는다. 키보드로 누르면 초점은 그대로', () => {
    const button = screen.getByRole('button', { name: '회차 종료' })
    act(() => button.focus())
    click('회차 종료')
    expect(document.activeElement).toBe(document.body)
    wait(4000)
    act(() => button.focus())
    click('회차 종료', 0)
    expect(document.activeElement).toBe(button)
    expect(fireEvent.keyDown(button, { key: 'Enter', repeat: true })).toBe(false) // 꾹 누르고 있어도 안 끝남
    expect(fireEvent.keyDown(button, { key: 'Enter' })).toBe(true)
  })

  it("서버가 멈춘 회차는 '처음으로'로 바로 나간다", () => {
    engine().emit({ type: 'engine.error', message: '그만', during: 'limit' })
    press('처음으로')
    expect(has('시작')).toBe(true)
  })
})

describe('끊겼다 다시 붙기', () => {
  it('같은 회차를 마지막 위치에서 이어서 열고, 열려 있던 이탈은 닫는다', () => {
    expect(engine().sentOf('session.start')).toMatchObject([{ show_id: '시험 공연', cue_file: 'test.csv', input: 'mic' }])
    expect(engine().sentOf('session.start')[0].resume).toBeUndefined()
    engine().emit(position(4), alert('adlib', T0))
    press('자동')
    expect(screen.getByText('멈춤 · 이탈 중')).toBeTruthy()

    engine().drop()
    expect(screen.getByText(/엔진과 연결이 끊겼어요/)).toBeTruthy()
    wait(1000)
    engine().open()
    expect(engine().sentOf('session.start')).toMatchObject([
      { show_id: '시험 공연', cue_file: 'test.csv', input: 'mic', resume: true, resume_cue_id: 4 },
    ])
    expect(engine().sentOf('session.start')[0].cue_csv).toContain('바람이 많이 부네')
    expect(screen.queryByText(/엔진과 연결이 끊겼어요/)).toBeNull()
    expect(screen.queryByText('멈춤 · 이탈 중')).toBeNull()
    expect(screen.getByRole('region', { name: '지금 대사' }).textContent).toMatch(/^지금#4/) // '복귀' 강조는 안 함
  })

  it('음성인식을 멈춰 뒀으면 이어서 연 뒤 다시 멈춘다', () => {
    press('음성인식 멈추기')
    expect(engine().sentOf('listen.set')).toEqual([{ type: 'listen.set', on: false }])
    reconnect()
    expect(engine().sent.map((m) => (m as { type: string }).type)).toEqual(['session.start', 'listen.set'])
    expect(engine().sentOf('listen.set')).toEqual([{ type: 'listen.set', on: false }])
    expect(has('음성인식 다시 켜기')).toBe(true)
  })

  it.each(['session.start', 'limit'] as const)('서버가 멈춘 회차(%s)는 다시 열지 않는다', (during) => {
    engine().emit({ type: 'engine.error', message: '그만', during })
    reconnect()
    expect(engine().sent).toEqual([])
  })

  it('음성인식 오류(recognize)였으면 이어서 연다', () => {
    engine().emit({ type: 'engine.error', message: '인식 실패', during: 'recognize' })
    reconnect()
    expect(engine().sentOf('session.start')).toHaveLength(1)
  })

  it('회차를 끝낸 뒤에는 다시 붙어도 열지 않는다', () => {
    endShow()
    expect(engine().sentOf('session.end')).toEqual([{ type: 'session.end', show_id: '시험 공연', client_id: CLIENT_ID }])
    reconnect()
    expect(engine().sent).toEqual([])
  })
})

describe('두 화면이 같이 쓰는 것', () => {
  it('팝업에서 보낸 애드리브는 팀 화면의 애드리브 칸에서 빠진다', () => {
    engine().emit(position(4), alert('adlib', T0))
    wait(1000)
    engine().emit(position(4, { confidence: 0.3, transcript: '우산이 또 없어졌네.' }))
    press(/^송출/)
    expect(engine().sentOf('subtitle.send')).toEqual([
      { type: 'subtitle.send', text: '[하나] 아니 조금만 더 열어 두자\n우산이 또 없어졌네.', source: 'recognized' },
    ])
    press('팀 화면')
    const panel = within(screen.getByRole('region', { name: '애드리브 임시 자막' }))
    expect(panel.getByPlaceholderText<HTMLTextAreaElement>(/이탈 뒤 들린 말/).value).toBe('')
    expect(panel.getByText('인식 수정')).toBeTruthy() // 보낸 기록은 같이 보임
  })

  it('보낸 애드리브와 메모는 이 브라우저에만 공연 이름으로 남는다', () => {
    press('직접 쓰기')
    fireEvent.change(screen.getByPlaceholderText('[이름] 관객에게 보낼 말'), { target: { value: '[두리] 잠깐만요' } })
    press(/^송출/)
    const memo = screen.getByLabelText('애드리브 메모')
    fireEvent.change(memo, { target: { value: '관객이 웃음' } })
    fireEvent.keyDown(memo, { key: 'Enter' })
    expect(JSON.parse(localStorage.getItem('helper.adlibLog')!)).toEqual([
      { show: '시험 공연', at: T0, adlib: '[두리] 잠깐만요', memo: '관객이 웃음' },
    ])
    expect(engine().sent.map((m) => (m as { type: string }).type)).toEqual(['session.start', 'subtitle.send'])
  })
})


describe('애드리브에 붙는 원래 대사', () => {
  const ADLIB = '산 지 일주일밖에 안 됐는데 어떡하지'
  const sent = () => {
    press(/^송출/)
    return engine().sentOf('subtitle.send').map((m) => m.text)
  }

  it('지금 줄이 불확실하면 그 앞의 확실했던 줄을 붙인다 (배우가 아직 안 한 대사가 먼저 나가지 않게)', () => {
    engine().emit(position(4), position(5, { confidence: 0.5, transcript: ADLIB }), alert('adlib', T0 - 1))
    expect(sent()).toEqual([`[하나] 아니 조금만 더 열어 두자\n${ADLIB}`])
  })

  it('확실했던 줄의 신뢰도가 나중에 떨어져도 그 줄을 붙이고, 직접 쓰기도 같다', () => {
    engine().emit(position(4), position(4, { confidence: 0.5 }))
    press('직접 쓰기')
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '잠깐만요' } })
    expect(sent()).toEqual(['[하나] 아니 조금만 더 열어 두자\n잠깐만요'])
  })

  it('확실했던 줄이 한 번도 없으면 애드리브만 보낸다', () => {
    engine().emit(position(5, { confidence: 0.5, transcript: ADLIB }), alert('adlib', T0 - 1))
    expect(sent()).toEqual([ADLIB])
  })

  it('새 회차에서는 지난 회차의 줄을 쓰지 않는다', () => {
    engine().emit(position(4))
    endShow()
    press('시작')
    engine().emit(position(5, { confidence: 0.5, transcript: ADLIB }), alert('adlib', T0 - 1))
    expect(sent()).toEqual([ADLIB])
  })
})
