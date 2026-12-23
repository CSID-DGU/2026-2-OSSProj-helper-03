// 1분 연습 (src/popup/PracticeScreen.tsx). 시작 화면에서 눌러 끝까지, 그리고 안내와 다르게 누른 경우

import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { FakeSocket } from './fakeSocket'

const coach = () => screen.getByRole('region', { name: '연습 안내' })
const card = () => screen.getByRole('region', { name: '애드리브' })
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const press = (name: string | RegExp) => fireEvent.click(button(name))
const step = () => within(coach()).getByText(/^연습 \d/).textContent
const pieces = () => within(screen.getByLabelText('들린 말 후보')).getAllByRole('button').reverse() // 화면은 아래에서부터 쌓음

/** 이 브라우저에 쓴 적이 있는 이름 전부 (썼다가 지운 것도) */
let written: string[]

beforeEach(() => {
  vi.useFakeTimers({ now: 1_000_000 })
  written = []
  const setItem = Storage.prototype.setItem
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key, value) {
    written.push(key)
    setItem.call(this, key, value)
  })
  render(<App />)
  FakeSocket.last.open()
  press('처음이세요? 1분 연습해 보기')
})

/** 연습은 어느 길로 가든 엔진에 아무것도 안 보내고, 브라우저에는 '해 봤음' 말고 아무것도 안 남긴다 */
function nothingLeaked(finished: boolean) {
  expect(FakeSocket.all).toHaveLength(1)
  expect(FakeSocket.last.sent).toEqual([])
  expect(written).toEqual(finished ? ['helper.practiced'] : [])
  expect(Object.keys(localStorage)).toEqual(finished ? ['helper.practiced'] : [])
}

/** 첫 단계에서 '애드리브 보내기' 단계로 */
const toSend = () => {
  expect(step()).toBe('연습 1 / 6')
  press('다음')
  expect(step()).toBe('연습 2 / 6')
}

/** '음성인식 멈추기' 단계부터 끝까지 */
const listenToEnd = () => {
  expect(step()).toBe('연습 5 / 6')
  press('음성인식 멈추기')
  expect(coach().textContent).toContain('멈췄어요')
  press('음성인식 다시 켜기')
  expect(step()).toBe('연습 6 / 6')
  press('시작 화면으로')
  expect(button('1분 연습 다시 하기')).toBeTruthy()
  nothingLeaked(true)
}

describe('안내대로', () => {
  it('보기 → 이름 넣어 보내기 → 복귀 보기 → 지우기 → 음성인식 멈췄다 켜기 → 끝', () => {
    const now = screen.getByRole('region', { name: '지금 대사' })
    expect(now.textContent).toContain('#103')
    expect(now.textContent).toContain('#104')
    expect(card().textContent).toContain('애드리브가 들리면 여기에 나타나요')

    toSend()
    fireEvent.click(pieces()[1])
    const input = within(screen.getByLabelText('고른 말 고치기')).getByRole<HTMLInputElement>('textbox')
    act(() => input.focus())
    expect(input.value).toBe('[] 산 지 일주일밖에 안 됐는데.')
    fireEvent.change(input, { target: { value: '[민수] 산 지 일주일밖에 안 됐는데.' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    // 관객 화면에 나갈 글자: 원래 대사 아래 줄에 애드리브. 배우는 다음 줄로 돌아옴
    expect(step()).toBe('연습 3 / 6')
    expect(coach().querySelector('.pp-coach-sent')?.textContent).toBe(
      '[지영] 그래도 문은 열어 두자. 누가 올지 모르잖아.\n[민수] 산 지 일주일밖에 안 됐는데.',
    )
    expect(screen.getByRole('region', { name: '지금 대사' }).textContent).toMatch(/^복귀#105/)

    press('다음')
    expect(step()).toBe('연습 4 / 6')
    press('지우기')
    listenToEnd()
  })

  it('실제 회차 버튼(회차 종료 · 팀 화면 · 관객 QR)은 없다', () => {
    for (const name of ['회차 종료', '팀 화면', '같이 보기', '관객 QR']) expect(screen.queryByRole('button', { name })).toBeNull()
  })

  it("자막 넘기기 '자동'을 켜면 연습에서는 안 나간다고 알려 준다", () => {
    press('자동')
    expect(screen.queryByText('말하는 줄을 따라 나가요')).toBeNull()
    expect(screen.getByText('멈춤 · 연습에서는 안 나가요')).toBeTruthy()
    press('수동')
    expect(screen.queryByText(/^멈춤/)).toBeNull()
    nothingLeaked(false)
  })

  it("안내와 '음성인식 멈추기' 버튼을 같이 위에 붙여 둔다 (내려도 안내가 버튼을 덮지 않게)", () => {
    const top = coach().parentElement!
    expect(top.className).toBe('pp-practice-top')
    expect(top.contains(button('음성인식 멈추기'))).toBe(true)
  })

  it('보낸 애드리브에 메모를 써도 기록에 남기지 않는다', () => {
    toSend()
    press(/^전부 송출/)
    const memo = screen.getByLabelText('애드리브 메모')
    fireEvent.change(memo, { target: { value: '관객이 웃음' } })
    fireEvent.keyDown(memo, { key: 'Enter' })
    expect(screen.getByText('저장됨')).toBeTruthy()
    nothingLeaked(false)
  })
})

describe('안내와 다르게 눌러도 막히지 않는다', () => {
  it('후보를 안 고르고 전부 송출', () => {
    toSend()
    press(/^전부 송출/)
    expect(step()).toBe('연습 3 / 6')
    expect(coach().querySelector('.pp-coach-sent')?.textContent).toMatch(/\n어, 우산이 또 뒤집어졌네\.\n산 지 일주일밖에 안 됐는데\.$/)
  })

  it('후보를 두 번 눌러 바로 송출', () => {
    toSend()
    const piece = pieces()[0]
    fireEvent.click(piece)
    fireEvent.click(piece)
    fireEvent.doubleClick(piece)
    expect(step()).toBe('연습 3 / 6')
    expect(coach().querySelector('.pp-coach-sent')?.textContent).toMatch(/\n어, 우산이 또 뒤집어졌네\.$/)
  })

  it('지우라는 단계에서 송출', () => {
    toSend()
    press(/^전부 송출/)
    press('다음')
    press(/^송출/)
    listenToEnd()
  })

  it("'직접 쓰기'를 먼저 열어 둔 채 다음으로 가도 들린 말 후보가 보인다", () => {
    press('직접 쓰기')
    expect(card().textContent).toContain('애드리브 직접 쓰기')
    toSend()
    expect(pieces()).toHaveLength(2)

    press(/^전부 송출/)
    press('직접 쓰기')
    press('다음')
    expect(step()).toBe('연습 4 / 6')
    expect(pieces()).toHaveLength(1)
  })

  it('음성인식을 일찍 멈추면 다시 켜라고 알려 주고, 켜면 하던 단계가 이어진다', () => {
    press('음성인식 멈추기')
    toSend()
    expect(coach().textContent).toContain('음성인식을 멈춰서 들린 말이 안 보여요')
    expect(coach().textContent).not.toContain('보낼 말을 누르고')
    expect(screen.queryByLabelText('들린 말 후보')).toBeNull()

    press('음성인식 다시 켜기')
    expect(step()).toBe('연습 2 / 6')
    expect(coach().textContent).toContain('보낼 말을 누르고')
    expect(pieces()).toHaveLength(2)
  })

  it('지우기 단계에서 멈춰도 같다', () => {
    toSend()
    press(/^전부 송출/)
    press('음성인식 멈추기')
    press('다음')
    expect(coach().textContent).toContain('음성인식을 멈춰서 들린 말이 안 보여요')
    press('음성인식 다시 켜기')
    expect(step()).toBe('연습 4 / 6')
    press('지우기')
    listenToEnd()
  })

  it('멈춘 채 직접 써서 마지막 단계에 오면 켜기만 하면 끝난다', () => {
    toSend()
    press(/^전부 송출/)
    press('음성인식 멈추기')
    press('다음')
    press('직접 쓰기')
    fireEvent.change(within(card()).getByPlaceholderText('[이름] 관객에게 보낼 말'), { target: { value: '잠깐만요' } })
    press(/^송출/)
    expect(step()).toBe('연습 5 / 6')
    expect(coach().textContent).toContain('멈췄어요')
    press('음성인식 다시 켜기')
    expect(step()).toBe('연습 6 / 6')
    nothingLeaked(true)
  })

  it('중간에 그만하면 시작 화면으로 돌아가고, 해 본 것으로 치지 않는다', () => {
    toSend()
    press(/^전부 송출/)
    press('그만하기')
    expect(button('처음이세요? 1분 연습해 보기')).toBeTruthy()
    nothingLeaked(false)
  })
})

describe('무엇을 눌러도 안내와 화면이 맞는다', () => {
  it("보내 볼 단계에서 '지우기'를 누르면 같은 말을 다시 띄우고 알려 준다", () => {
    toSend()
    fireEvent.click(pieces()[0])
    press('지우기')
    expect(step()).toBe('연습 2 / 6')
    expect(coach().textContent).toContain('다시 띄웠어요')
    expect(pieces()).toHaveLength(2)
    expect(pieces().map((p) => p.getAttribute('aria-pressed'))).toEqual(['false', 'false'])

    press('지우기') // 몇 번을 지워도
    press(/^전부 송출/)
    expect(step()).toBe('연습 3 / 6')
    press('다음')
    press('지우기')
    listenToEnd()
  })

  it('보낼 말을 고른 채 음성인식을 멈추면 들린 말도 같이 사라지고, 켜면 다시 뜬다', () => {
    toSend()
    fireEvent.click(pieces()[0])
    press('음성인식 멈추기')
    expect(coach().textContent).toContain('들린 말이 안 보여요')
    expect(screen.queryByLabelText('들린 말 후보')).toBeNull()
    press('음성인식 다시 켜기')
    expect(pieces()).toHaveLength(2)
  })

  it("멈춘 동안 '직접 쓰기'를 열었어도 다시 켜면 들린 말이 뜬다", () => {
    press('음성인식 멈추기')
    toSend()
    press('직접 쓰기')
    press('음성인식 다시 켜기')
    expect(coach().textContent).toContain('보낼 말을 누르고')
    expect(pieces()).toHaveLength(2)
  })

  it("복귀를 보는 단계는 오래 봐도 '복귀'가 그대로다", () => {
    toSend()
    press(/^전부 송출/)
    act(() => vi.advanceTimersByTime(60_000))
    expect(coach().textContent).toContain("'복귀'와 번호가 보여요")
    expect(screen.getByRole('region', { name: '지금 대사' }).textContent).toMatch(/^복귀#105/)
  })

  // 많이 눌러 보므로 화면을 글자로 바로 찾는다 (역할로 찾으면 열 배쯤 느림)
  const all = () => [...document.querySelectorAll('button')]
  const has = (name: string) => all().some((b) => b.textContent === name)
  const tap = (name: string) => fireEvent.click(all().find((b) => b.textContent === name)!)
  const heardShown = () => document.querySelector('[aria-label="들린 말 후보"]') !== null
  const guide = () => document.querySelector('[aria-label="연습 안내"]')?.textContent ?? ''
  const nowLine = () => document.querySelector('[aria-label="지금 대사"]')?.textContent ?? ''
  const finished = () => guide().startsWith('연습 6 / 6')

  /** 안내가 말하는 것이 지금 화면에 있는지 */
  const matches = () => {
    const text = guide()
    if (text.includes('보낼 말을 누르고')) return heardShown()
    if (text.includes('지우기를 누르세요')) return heardShown() && has('지우기')
    if (text.includes('들린 말이 안 보여요')) return !heardShown() && has('음성인식 다시 켜기')
    if (text.includes("'복귀'")) return nowLine().startsWith('복귀#')
    if (text.includes('음성인식 다시 켜기를')) return has('음성인식 다시 켜기')
    if (text.includes('음성인식 멈추기를')) return has('음성인식 멈추기')
    return text.includes('시작 화면으로') || text.includes('다음 대사가 나와요')
  }

  /** 안내가 시키는 것을 한 번 한다 */
  const obey = () => {
    const text = guide()
    if (text.includes('음성인식 다시 켜기를')) tap('음성인식 다시 켜기')
    else if (text.includes('음성인식 멈추기를')) tap('음성인식 멈추기')
    else if (text.includes('지우기를 누르세요')) tap('지우기')
    else if (text.includes('보낼 말을 누르고')) fireEvent.doubleClick(document.querySelector('.pp-piece')!)
    else tap('다음')
  }

  it('아무거나 스무 번씩 눌러도 안내와 화면이 어긋나지 않고, 거기서 안내대로 하면 끝난다', () => {
    let seed = 1216
    const pick = (n: number) => (seed = (seed * 48271) % 2147483647) % n // 늘 같은 순서로 누르게
    for (let walk = 0; walk < 25; walk++) {
      const did: string[] = []
      for (let i = 0; i < 20 && !finished(); i++) {
        const buttons = all().filter((b) => !b.disabled && b.textContent !== '그만하기')
        const b = buttons[pick(buttons.length)]
        did.push(`${guide().slice(0, 8)} ${b.textContent}`)
        fireEvent.click(b)
        if (pick(4) === 0) act(() => vi.advanceTimersByTime(12_000)) // 가끔은 한참 읽음
        const field = document.querySelector<HTMLElement>('.pp-adlib-text')
        if (field && pick(3) === 0) act(() => field.focus())
        expect(matches(), `${did.join(' → ')}\n안내: ${guide()}`).toBe(true)
      }
      for (let i = 0; i < 8 && !finished(); i++) obey()
      expect(finished(), `막힘: ${did.join(' → ')}`).toBe(true)
      tap('시작 화면으로')
      tap('1분 연습 다시 하기')
    }
  }, 20_000) // 25판을 도느라 다른 시험보다 오래 걸림. 바쁜 컴퓨터에서 기본 제한(5초)을 넘긴 적이 있음
})
