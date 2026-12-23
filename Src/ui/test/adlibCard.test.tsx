// 팝업 애드리브 카드 (src/popup/AdlibCard.tsx): [ ] 커서 자리, 고르던 것 붙잡아 두기, 송출 · 지우기

import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AdlibCard } from '../src/popup/AdlibCard'
import type { DeviationAlert } from '../src/protocol'
import { ADLIB_LINGER_MS } from '../src/settings'
import type { DeviationLogEntry, RecognitionEntry } from '../src/useEngine'
import { alert, CUES } from './fixtures'

const T0 = 1_000_000
const cueById = new Map(CUES.map((c) => [c.id, c]))

interface State {
  deviation: DeviationAlert | null
  deviationLog: DeviationLogEntry[]
  recognitionLog: RecognitionEntry[]
  now: number
  anchorCueId: number | null
  consumedFloor?: number
}

const heard = (at: number, transcript: string): RecognitionEntry => ({ at, heardAt: at, cueId: 4, confidence: 0.3, transcript })
const logged = (since: number, returnCueId: number | null = null, returnedAt: number | null = null): DeviationLogEntry => ({
  since, deviationType: 'adlib', returnCueId, returnedAt, soft: false,
})

/** 4번 줄 뒤에 애드리브가 시작돼 두 문장이 들린 상태 */
const ADLIB: State = {
  deviation: alert('adlib', T0),
  deviationLog: [logged(T0)],
  recognitionLog: [heard(T0 + 1000, '우산이 또 없어졌네. 누가 가져간 거야?')],
  now: T0 + 1500,
  anchorCueId: 4,
}
const LINE4 = '[하나] 아니 조금만 더 열어 두자'

function card(first: State = ADLIB) {
  const onSend = vi.fn<(...args: unknown[]) => boolean>(() => true)
  const onClear = vi.fn()
  let state = first
  const ui = () => <AdlibCard {...state} cueById={cueById} onSend={onSend} onClear={onClear} />
  const view = render(ui())
  return {
    set: (more: Partial<State>) => {
      state = { ...state, ...more }
      view.rerender(ui())
    },
    hear: (at: number, transcript: string) => {
      state = { ...state, now: at, recognitionLog: [...state.recognitionLog, heard(at, transcript)] }
      view.rerender(ui())
    },
    onSend,
    onClear,
    /** 관객 화면에 나간 글자들 */
    subtitles: () => onSend.mock.calls.map(([subtitle]) => subtitle as string),
  }
}

const list = () => screen.queryByLabelText('들린 말 후보')
/** 후보 글자들 (들린 순서) */
const pieces = () => (list() ? within(list()!).getAllByRole('button').reverse() : [])
const texts = () => pieces().map((b) => b.textContent)
const inputs = () => (screen.queryByLabelText('고른 말 고치기')?.querySelectorAll('input') ?? []) as NodeListOf<HTMLInputElement>
const idle = () => screen.queryByText('애드리브가 들리면 여기에 나타나요') !== null
const press = (name: RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const caret = (el: HTMLInputElement | HTMLTextAreaElement) => [el.selectionStart, el.selectionEnd]

/**
 * 마우스로 입력칸 누르기. 브라우저는 누르는 순간 초점을 주고 누른 자리에 커서를 둔다.
 * 뗄 때는 입력칸이 아래로 밀려 있을 수 있어서 떼는 곳(upOn)을 따로 준다
 */
function clickInto(el: HTMLInputElement | HTMLTextAreaElement, offset: number, upOn: Element = el) {
  fireEvent.mouseDown(el)
  act(() => el.focus())
  el.setSelectionRange(offset, offset)
  fireEvent.mouseUp(upOn)
}

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
})

describe('이름 칸 [ ] 커서', () => {
  it('입력칸을 처음 누르면 맨 앞에 [] 를 넣고 그 안에 커서를 둔다', () => {
    card()
    fireEvent.click(pieces()[0])
    clickInto(inputs()[0], 9)
    expect(inputs()[0].value).toBe('[] 우산이 또 없어졌네.')
    expect(caret(inputs()[0])).toEqual([1, 1])
  })

  it('누르는 사이 입력칸이 밀려 칸 밖에서 떼도 커서는 [] 안이다', () => {
    card()
    fireEvent.click(pieces()[0])
    clickInto(inputs()[0], 9, document.body)
    expect(caret(inputs()[0])).toEqual([1, 1])
  })

  it('Tab 으로 들어가도 [] 안이다', () => {
    card()
    fireEvent.click(pieces()[0])
    act(() => inputs()[0].focus())
    expect(caret(inputs()[0])).toEqual([1, 1])
  })

  it('한 번만 옮긴다: 이름을 치는 중이나 다시 눌렀을 때는 커서를 건드리지 않는다', () => {
    const c = card()
    fireEvent.click(pieces()[0])
    const input = inputs()[0]
    clickInto(input, 9)
    fireEvent.change(input, { target: { value: '[하] 우산이 또 없어졌네.' } })
    input.setSelectionRange(2, 2)
    c.set({ now: T0 + 2000 }) // 0.5초마다 다시 그려짐
    expect(caret(input)).toEqual([2, 2])

    act(() => input.blur())
    clickInto(input, 7)
    expect(input.value).toBe('[하] 우산이 또 없어졌네.')
    expect(caret(input)).toEqual([7, 7])
  })

  it("'직접 쓰기'도 [] 안에서 시작한다", () => {
    card({ ...ADLIB, deviation: null, deviationLog: [], recognitionLog: [] })
    press(/^직접 쓰기/)
    const box = screen.getByPlaceholderText<HTMLTextAreaElement>('[이름] 관객에게 보낼 말')
    expect(box.value).toBe('[] ')
    expect(caret(box)).toEqual([1, 1])
    clickInto(box, 3)
    expect(caret(box)).toEqual([1, 1])
  })

  it('이미 [이름] 으로 시작하는 말에는 더 넣지 않는다', () => {
    card({ ...ADLIB, recognitionLog: [heard(T0 + 1000, '[하나] 우산이 없네.')] })
    fireEvent.click(pieces()[0])
    act(() => inputs()[0].focus())
    expect(inputs()[0].value).toBe('[하나] 우산이 없네.')
  })
})

describe('보내기', () => {
  it('고른 후보만 고친 글자로, 원래 대사 아래 줄에 나간다. 비워 둔 [] 는 지운다', () => {
    const c = card()
    pieces().forEach((p) => fireEvent.click(p))
    act(() => inputs()[0].focus())
    fireEvent.change(inputs()[1], { target: { value: '[두리] 누가 가져갔어?' } })
    press(/^고른 2줄 송출/)
    expect(c.onSend).toHaveBeenCalledExactlyOnceWith(
      `${LINE4}\n우산이 또 없어졌네.\n[두리] 누가 가져갔어?`, 'recognized', '우산이 또 없어졌네.\n[두리] 누가 가져갔어?', 4, T0 + 1000,
    )
    expect(idle()).toBe(true)
  })

  it('입력칸에서 Enter 로 보낸다. 한글을 조합하는 중의 Enter 는 보내지 않는다', () => {
    const c = card()
    fireEvent.click(pieces()[1])
    fireEvent.keyDown(inputs()[0], { key: 'Enter', isComposing: true })
    expect(c.onSend).not.toHaveBeenCalled()
    fireEvent.keyDown(inputs()[0], { key: 'Enter' })
    expect(c.subtitles()).toEqual([`${LINE4}\n누가 가져간 거야?`])
  })

  it('두 번 누르면 그 후보만 바로 보내고, 뒤 후보는 남는다', () => {
    const c = card()
    fireEvent.click(pieces()[0])
    fireEvent.click(pieces()[0])
    fireEvent.doubleClick(pieces()[0])
    expect(c.subtitles()).toEqual([`${LINE4}\n우산이 또 없어졌네.`])
    expect(texts()).toEqual(['누가 가져간 거야?'])
  })

  it('안 고르면 전부 보내고 비운다. 그 뒤에 들린 말만 다시 뜬다', () => {
    const c = card()
    press(/^전부 송출/)
    expect(c.subtitles()).toEqual([`${LINE4}\n우산이 또 없어졌네.\n누가 가져간 거야?`])
    expect(idle()).toBe(true)
    c.hear(T0 + 3000, '아 여기 있었구나.')
    expect(texts()).toEqual(['아 여기 있었구나.'])
  })

  it('지우기는 보내지 않고 비운다', () => {
    const c = card()
    press(/^지우기/)
    expect(c.onSend).not.toHaveBeenCalled()
    expect(c.onClear).toHaveBeenCalledOnce()
    expect(idle()).toBe(true)
  })

  it('원래 대사는 알림이 처음 온 순간의 줄이고, 끄면 애드리브만 나간다', () => {
    const c = card()
    c.set({ anchorCueId: 6 })
    expect(screen.getByLabelText('보낼 자막 미리보기').textContent).toContain('아니 조금만 더 열어 두자')
    fireEvent.click(screen.getByRole('checkbox'))
    press(/^전부 송출/)
    expect(c.onSend.mock.calls[0].slice(0, 4)).toEqual([
      '우산이 또 없어졌네.\n누가 가져간 거야?', 'recognized', '우산이 또 없어졌네.\n누가 가져간 거야?', null,
    ])
  })

  it('팀 화면에서 이미 보낸 말은 빼고 보여 준다', () => {
    const c = card()
    c.hear(T0 + 3000, '아 여기 있었구나.')
    c.set({ consumedFloor: T0 + 1000 })
    expect(texts()).toEqual(['아 여기 있었구나.'])
  })
})

describe('고르던 것 붙잡아 두기', () => {
  /** 5번 줄로 복귀 (복귀 알림과 함께 온 5번 줄 인식 포함) */
  const comeBack = (c: ReturnType<typeof card>, at: number) => {
    c.hear(at - 50, '그러면 차를 한 잔 끓일게')
    c.set({ now: at, anchorCueId: 5, deviation: alert('adlib', T0, 5), deviationLog: [logged(T0, 5, at)] })
  }

  it('고치는 중에 복귀 · 새 인식이 와도 후보와 고친 글자가 그대로고, 그대로 나간다', () => {
    const c = card()
    fireEvent.click(pieces()[1])
    fireEvent.change(inputs()[0], { target: { value: '[두리] 누가 가져갔어?' } })
    comeBack(c, T0 + 4000)
    c.set({ now: T0 + 4000 + ADLIB_LINGER_MS * 2 }) // 오래 고쳐도
    expect(inputs()[0].value).toBe('[두리] 누가 가져갔어?')
    press(/^고른 1줄 송출/)
    expect(c.subtitles()).toEqual([`${LINE4}\n[두리] 누가 가져갔어?`])
  })

  it('복귀 바로 앞에 들린 말을 고르던 중이어도 사라지지 않는다', () => {
    const c = card()
    c.hear(T0 + 3900, '아 여기 있었구나.')
    fireEvent.click(pieces()[2])
    comeBack(c, T0 + 4000)
    expect(texts()).toEqual(['우산이 또 없어졌네.', '누가 가져간 거야?', '아 여기 있었구나.'])
    press(/^고른 1줄 송출/)
    expect(c.subtitles()).toEqual([`${LINE4}\n아 여기 있었구나.`])
  })

  it('고르는 중에 이어서 들린 말은 고른 후보를 바꾸지 않고 뒤에 새 후보로 붙는다', () => {
    const c = card({ ...ADLIB, recognitionLog: [heard(T0 + 1000, '우산이 또 없어졌네 누가')] })
    fireEvent.click(pieces()[0])
    c.hear(T0 + 2000, '또 없어졌네 누가 가져간 거야')
    expect(texts()).toEqual(['우산이 또 없어졌네 누가', '가져간 거야'])
    expect(pieces()[0].getAttribute('aria-pressed')).toBe('true')
  })

  it('고르는 중에 새 애드리브가 시작되면 알려만 주고, 보낸 뒤에 넘어간다', () => {
    const c = card()
    fireEvent.click(pieces()[0])
    comeBack(c, T0 + 4000)
    const since = T0 + 6000
    c.set({ now: since, anchorCueId: 6, deviation: alert('adlib', since), deviationLog: [logged(T0, 5, T0 + 4000), logged(since)] })
    c.hear(since + 1000, '꿀단지가 비었네.')
    expect(screen.getByText(/새 애드리브가 또 들렸어요/)).toBeTruthy()
    expect(pieces()[0].textContent).toBe('우산이 또 없어졌네.')

    press(/^고른 1줄 송출/)
    expect(c.subtitles()).toEqual([`${LINE4}\n우산이 또 없어졌네.`])
    expect(texts()).toEqual(['꿀단지가 비었네.'])
    press(/^송출/)
    expect(c.subtitles()[1]).toBe('[하나] 꿀도 한 숟갈 넣어 줘\n꿀단지가 비었네.')
  })

  it('안 고르고 있으면 복귀 뒤 15초 동안만 남고, 돌아온 줄은 후보에 넣지 않는다', () => {
    const c = card()
    comeBack(c, T0 + 4000)
    expect(texts()).toEqual(['우산이 또 없어졌네.', '누가 가져간 거야?'])
    c.set({ now: T0 + 4000 + ADLIB_LINGER_MS })
    expect(idle()).toBe(true)
  })
})


describe('못 보낸 글이 남아 있는 동안 들린 애드리브', () => {
  const box = () => screen.queryByRole<HTMLTextAreaElement>('textbox')
  const QUIET: State = { ...ADLIB, deviation: null, deviationLog: [], recognitionLog: [] }
  /** 끊긴 동안 직접 쓴 글을 못 보낸 뒤, 다시 붙어 새 애드리브가 들림 */
  const left = () => {
    const c = card(QUIET)
    press(/^직접 쓰기/)
    fireEvent.change(box()!, { target: { value: '찻잔이 또 깨졌네' } })
    c.onSend.mockReturnValueOnce(false)
    press(/^송출/)
    c.onSend.mockClear()
    c.set({ deviation: alert('adlib', T0 + 5000), deviationLog: [logged(T0 + 5000)], anchorCueId: 6 })
    c.hear(T0 + 6000, '우산이 또 없어졌네. 누가 가져간 거야?')
    return c
  }

  it('쓴 글은 그대로 두고, 들린 말로 바꿔 봤다가 돌아올 수 있다', () => {
    left()
    expect(box()?.value).toBe('찻잔이 또 깨졌네')
    press(/^들린 말 보기/)
    expect(texts()).toEqual(['우산이 또 없어졌네.', '누가 가져간 거야?'])
    press(/^쓴 글 보기/)
    expect(box()?.value).toBe('찻잔이 또 깨졌네')
    expect(screen.getByText(/송출되지 않았어요/)).toBeTruthy()
  })

  it('글을 보내면 원래 붙을 대사에 붙어 나가고, 그동안 들린 후보가 뜬다', () => {
    const c = left()
    press(/^송출/)
    expect(c.subtitles()).toEqual([`${LINE4}\n찻잔이 또 깨졌네`])
    expect(box()).toBeNull()
    expect(texts()).toEqual(['우산이 또 없어졌네.', '누가 가져간 거야?'])
  })

  it('글을 지워도 후보는 남는다', () => {
    left()
    press(/^지우기/)
    expect(box()).toBeNull()
    expect(texts()).toHaveLength(2)
  })

  it('들린 말을 먼저 보내거나 지우면 쓴 글로 돌아온다', () => {
    const c = left()
    press(/^들린 말 보기/)
    press(/^전부 송출/)
    expect(c.subtitles()).toEqual(['[하나] 꿀도 한 숟갈 넣어 줘\n우산이 또 없어졌네.\n누가 가져간 거야?'])
    expect(box()?.value).toBe('찻잔이 또 깨졌네')
    c.hear(T0 + 7000, '아까 분명히 여기 있었는데')
    press(/^들린 말 보기/)
    press(/^지우기/)
    expect(box()?.value).toBe('찻잔이 또 깨졌네')
    c.set({ now: T0 + 60_000 })
    press(/^송출/)
    expect(c.subtitles()).toHaveLength(2)
    expect(idle()).toBe(true)
  })

  it('끊기지 않고 보낸 직접 쓰기는 예전처럼 그때까지 들린 말도 보낸 것으로 친다', () => {
    const c = card(QUIET)
    press(/^직접 쓰기/)
    fireEvent.change(box()!, { target: { value: '찻잔이 또 깨졌네' } })
    c.set({ deviation: alert('adlib', T0), deviationLog: [logged(T0)] })
    c.hear(T0 + 1000, '찻잔이 또 깨졌네')
    expect(screen.queryByRole('button', { name: /^들린 말 보기/ })).toBeNull()
    press(/^송출/)
    expect(idle()).toBe(true)
  })
})

describe('연결이 끊겨 못 보낸 알림', () => {
  const notice = () => screen.queryByText(/연결이 끊겨 송출되지 않았어요/)

  it('후보를 그대로 두고 알리고, 다음 송출이 나가면 내린다', () => {
    const s = card()
    s.onSend.mockReturnValueOnce(false)
    press(/^전부 송출/)
    expect(notice()).toBeTruthy()
    expect(texts()).toHaveLength(2)
    press(/^전부 송출/)
    expect(notice()).toBeNull()
    expect(s.onSend).toHaveBeenCalledTimes(2)
  })

  it('카드가 닫힌 뒤 다음 애드리브에는 남아 있지 않다', () => {
    const s = card()
    s.onSend.mockReturnValueOnce(false)
    press(/^전부 송출/)
    const back = T0 + 3000
    s.set({ deviation: alert('adlib', T0, 5), deviationLog: [logged(T0, 5, back)], now: back + ADLIB_LINGER_MS })
    expect(idle()).toBe(true)
    const again = back + ADLIB_LINGER_MS + 5000
    s.set({ deviation: alert('adlib', again), deviationLog: [logged(T0, 5, back), logged(again)], now: again })
    s.hear(again + 1000, '찻잔이 또 깨졌네')
    expect(texts()).toEqual(['찻잔이 또 깨졌네'])
    expect(notice()).toBeNull()
  })
})
