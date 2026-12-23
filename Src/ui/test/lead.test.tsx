// 앞당겨 띄운 줄 (whisper 의 lead_pace: position.update 의 lead · heard_id · heard_confidence).
// 화면에 띄우고 손으로 보내는 줄만 앞당기고, 저절로 나가는 줄 · 멈춘 까닭 · 이어 여는 줄 · 기록은 앞당기지 않을 때와 같아야 한다

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import type { ServerMessage } from '../src/protocol'
import { FakeSocket } from './fakeSocket'
import { alert, CUES, position, rememberShow } from './fixtures'

const T0 = 1_000_000
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }))
const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const engine = () => FakeSocket.last
const text = (selector: string) => document.querySelector(selector)?.textContent ?? ''

/** 앞당긴 줄: 배우는 heard 를 말하는 중이고 화면 줄은 그다음 줄 */
const lead = (heard: number, confidence = 0.9, transcript = '') =>
  position(heard + 1, { confidence: 0.5, transcript, lead: true, heard_id: heard, heard_confidence: confidence })

function start() {
  rememberShow()
  render(<App />)
  engine().open()
  press('시작')
}
const teamView = () => press('팀 화면')

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
})

describe('보여 주는 글', () => {
  it("팀 화면: 앞당긴 줄은 '예상 위치 (아직 안 들림)'이고 꾸민 신뢰도(0.50)와 불확실 색을 안 쓴다. 들리면 '추정 위치'로", () => {
    start()
    teamView()
    engine().emit(position(3))
    expect(text('.cue-current')).toContain('추정 위치 · 신뢰도 0.90')
    engine().emit(lead(3))
    expect(text('.cue-current')).toContain('#4')
    expect(text('.cue-current')).toContain('예상 위치 (아직 안 들림)')
    expect(text('.cue-current')).not.toMatch(/불확실|신뢰도/)
    expect(document.querySelector('.cue-current')?.className).toMatch(/cue-ahead/)
    expect(document.querySelector('.cue-uncertain')).toBeNull()
    fireEvent.keyDown(document.body, { code: 'Space' }) // 송출 칸은 들은 줄을 보낸 뒤에 앞당긴 줄로 바뀐다
    expect(text('.send-head')).toContain('아직 안 들림')
    engine().emit(position(4))
    expect(text('.cue-current')).toContain('추정 위치 · 신뢰도 0.90')
    expect(document.body.textContent).not.toMatch(/예상|아직 안 들림/)
  })

  it('앞당긴 동안 들은 줄이 불확실해지면 지금처럼 불확실로 보여 주고 자동도 멈춘다', () => {
    start()
    teamView()
    press(/^자막 넘기기/)
    engine().emit(position(3), lead(3))
    expect(screen.getByText('자동 송출 중')).toBeTruthy()
    engine().emit(position(4, { confidence: 0.5 }), lead(4, 0.4))
    expect(text('.cue-current')).toContain('불확실 · 신뢰도 0.40')
    expect(document.querySelector('.cue-current')?.className).toMatch(/cue-uncertain/)
    expect(document.querySelector('.cue-ahead')).toBeNull()
    expect(screen.getByText('자동 멈춤 · 위치 불확실')).toBeTruthy()
  })

  it("팝업: '지금' 자리가 '예상'으로 바뀌고, 자동이어도 '위치 불확실'로 멈추지 않는다", () => {
    start()
    press('자동')
    engine().emit(position(3))
    expect(text('.pp-script .pp-tag')).toBe('지금')
    engine().emit(lead(3))
    expect(text('.pp-script .pp-tag')).toBe('예상')
    expect(text('.pp-now')).toContain('아니 조금만')
    expect(screen.getByText('말하는 줄을 따라 나가요')).toBeTruthy()
    engine().emit(position(4))
    expect(text('.pp-script .pp-tag')).toBe('지금')
  })

  it('표시에 들은 줄이 빠져 있으면 앞당긴 줄로 보지 않는다', () => {
    start()
    teamView()
    engine().emit(position(4, { confidence: 0.5, lead: true }))
    expect(text('.cue-current')).toContain('불확실 · 신뢰도 0.50')
  })
})

describe('손으로 넘길 때', () => {
  const key = (code: string) => fireEvent.keyDown(document.body, { code })
  const sent = () => engine().sentOf('cue.send').map((m) => m.cue_id)
  /** 송출 칸(추천 큐)의 줄 */
  const slot = () => text('.send-id')

  it('Space 는 들은 줄을 먼저 보내고 그다음에 앞당긴 줄을 보낸다. 그 줄이 들려도 자동이 다시 보내지 않는다', () => {
    start()
    teamView()
    engine().emit(position(3), lead(3))
    expect([slot(), text('.send-head')]).toEqual(['#3', '추천 큐'])
    expect(text('.cue-current')).toContain('예상 위치 (아직 안 들림)') // 대본 목록은 그동안에도 앞당긴 줄
    key('Space')
    expect(slot()).toBe('#4')
    key('Space')
    press(/^자막 넘기기/)
    engine().emit(position(4))
    expect(engine().sentOf('cue.send').map((m) => [m.cue_id, m.auto])).toEqual([[3, false], [4, false]])
  })

  it.each([false, true])('줄이 바뀌고 1초 뒤에 Space 를 누르면 빠지는 줄이 없다 (앞당김 %s)', (leads) => {
    start()
    teamView()
    for (const heard of [2, 3, 4, 5, 6, 7]) {
      engine().emit(position(heard))
      wait(300)
      if (leads && heard < 7) engine().emit(lead(heard)) // 7 다음은 음향이라 앞당기지 않음
      wait(700)
      key('Space')
    }
    expect(sent()).toEqual([2, 3, 4, 5, 6, 7])
  })

  it('안 보낸 줄에 붙들리지 않는다: 들은 줄이 넘어가면 새 줄로 바뀌고, 앞당긴 줄을 먼저 보냈으면 지난 줄로 돌아오지 않는다', () => {
    start()
    teamView()
    engine().emit(position(3), lead(3))
    engine().emit(position(4), lead(4)) // 3 은 일부러 안 보냄
    expect(slot()).toBe('#4')
    fireEvent.click(document.querySelector('.send-button')!)
    key('ArrowDown') // 앞당긴 5 를 먼저 보냄
    expect([slot(), sent()]).toEqual(['#5', [4, 5]])
    engine().emit(position(5), lead(5))
    expect(slot()).toBe('#6')
  })

  it('들은 줄이 안 나갔다는 답이 오면 송출 칸이 그 줄로 돌아온다', () => {
    start()
    teamView()
    engine().emit({ type: 'link.ping', t: 1 }, position(3), lead(3))
    key('Space')
    expect(slot()).toBe('#4')
    engine().emit({ type: 'send.ack', n: engine().sentOf('cue.send')[0].n!, sent: false, why: 'late' })
    expect(slot()).toBe('#3')
  })

  // 복귀 줄을 추천 칸에 10초 고정해서, 보낸 뒤에도 Space 가 그 줄만 거듭 보내고 다음 두 줄이 빠졌음 (QA 12/24)
  describe.each([false, true])('애드리브 뒤 대본으로 돌아왔을 때 (앞당김 %s)', (leads) => {
    /** 배우가 그 줄을 말함. 앞당기는 엔진이면 곧이어 다음 줄을 띄움 */
    const say = (id: number, ...more: ServerMessage[]) => engine().emit(position(id), ...more, ...(leads ? [lead(id)] : []))
    /** 애드리브를 하다가 그 줄로 돌아옴 */
    const comeBack = (id: number) => {
      const since = Date.now()
      engine().emit(alert('adlib', since))
      wait(4000)
      say(id, alert('adlib', since, id))
    }

    it("말할 때마다 Space 를 누르면 세 줄이 한 번씩 나간다. 대본 목록의 '복귀' 표시는 10초 그대로", () => {
      start()
      teamView()
      say(3)
      key('Space')
      comeBack(4)
      expect(slot()).toBe('#4')
      key('Space')
      expect(slot()).toBe(leads ? '#5' : '#4')
      for (const id of [5, 6]) {
        wait(1700)
        say(id)
        expect(slot()).toBe(`#${id}`)
        key('Space')
      }
      expect(sent()).toEqual([3, 4, 5, 6])
      expect(text('.cue-return')).toContain('#4')
      wait(7000)
      expect(document.querySelector('.cue-return')).toBeNull()
    })

    it('복귀 줄을 아직 안 보냈으면 배우가 다음 줄로 가도 그 줄을 먼저 권한다', () => {
      start()
      teamView()
      comeBack(4)
      wait(1700)
      say(5)
      expect(slot()).toBe('#4')
      key('Space')
      expect(slot()).toBe('#5')
      key('Space')
      expect(sent()).toEqual([4, 5])
    })

    it('복귀 줄이 안 나갔다는 답이 오거나 답이 없으면 그 줄로 돌아온다', () => {
      start()
      teamView()
      engine().emit({ type: 'link.ping', t: 1 })
      comeBack(4)
      say(5)
      const answer = (ok: boolean) =>
        engine().emit({ type: 'send.ack', n: engine().sentOf('cue.send').at(-1)!.n!, sent: ok, ...(ok ? {} : { why: 'late' as const }) })
      key('Space')
      answer(false)
      expect(slot()).toBe('#4')
      key('Space')
      expect(slot()).toBe('#5')
      wait(2500) // 답이 없음
      expect(slot()).toBe('#4')
      key('Space')
      answer(true)
      expect([slot(), sent()]).toEqual(['#5', [4, 4, 4]])
    })

    it.each([
      ['누르면 그 줄이 다시 나가고', true, [4, 4, 5]],
      ['안 누르면', false, [4, 5]],
    ])('애드리브 전에 보낸 줄로 돌아왔을 때 Space 를 %s, 배우가 다음 줄로 가면 바로 따라간다', (_, again, all) => {
      start()
      teamView()
      say(4)
      key('Space')
      wait(1000)
      comeBack(4)
      expect(slot()).toBe('#4') // 앞당긴 5 는 아직 안 한 줄
      if (again) key('Space')
      wait(1700)
      say(5)
      expect(slot()).toBe('#5')
      key('Space')
      expect(sent()).toEqual(all)
    })

    // 엔진이 틀린 줄로 돌아왔을 때 목록에서 맞는 줄을 눌러도 10초 동안 Space 가 틀린 줄을 보냈음 (12/24)
    const click = (id: number) => fireEvent.click(document.querySelectorAll('[title="누르면 여기로 위치 맞추기"]')[CUES.findIndex((c) => c.id === id)])
    /** 목록에서 줄을 누르고 엔진이 옮긴 위치를 답함 */
    const jumpTo = (id: number) => {
      click(id)
      expect(engine().sentOf('position.set').at(-1)?.cue_id).toBe(id)
      engine().emit(position(id, { confidence: 1 }), ...(leads ? [lead(id, 1)] : []))
    }

    it("안 보낸 채 목록에서 다른 줄을 누르면 그 줄을 권한다. '복귀' 표시는 그대로고, 다음에 돌아오면 다시 고정한다", () => {
      start()
      teamView()
      comeBack(4)
      jumpTo(6)
      expect([slot(), text('.cue-return .tag-return')]).toEqual(['#6', '복귀'])
      key('Space')
      expect(sent()).toEqual([6])
      wait(1000)
      comeBack(3)
      say(4)
      expect(slot()).toBe('#3')
    })

    it('엔진이 답하기 전에 Space 를 눌러도 누른 줄이 나간다', () => {
      start()
      teamView()
      comeBack(4)
      click(6)
      expect(slot()).toBe('#6')
      key('Space')
      engine().emit(position(6, { confidence: 1 }))
      say(7)
      key('Space')
      expect(sent()).toEqual([6, 7])
    })

    it('돌아온 줄을 다시 누른 것과 끊긴 동안 누른 것은 옮긴 것이 아니라서 계속 고정한다', () => {
      start()
      teamView()
      comeBack(4)
      jumpTo(4)
      say(5)
      expect(slot()).toBe('#4')
      engine().drop()
      click(6)
      expect(slot()).toBe('#4')
    })

    it('시간 제한으로 멈춘 뒤에도 누른 줄을 권한다', () => {
      start()
      teamView()
      comeBack(4)
      engine().emit({ type: 'engine.error', during: 'limit', message: '한 회차는 3시간까지' })
      click(6)
      engine().emit(position(6, { confidence: 1 }))
      expect(slot()).toBe('#6')
      key('Space')
      expect(sent()).toEqual([6])
    })

    it('앞에서 보낸 줄부터 다시 하면 그 줄부터 차례로 권한다', () => {
      start()
      teamView()
      for (const id of [3, 4, 5]) {
        say(id)
        key('Space')
      }
      say(3, alert('repeat', Date.now(), 3))
      for (const id of [3, 4]) {
        say(id)
        expect(slot()).toBe(`#${id}`)
        key('Space')
        wait(1700)
      }
      expect(sent()).toEqual([3, 4, 5, 3, 4])
    })
  })

  it('가사는 묶음을 보냈으면 그 묶음 안의 줄을 다시 권하지 않고, 묶음이 끝나면 다음 줄을 권한다', () => {
    start()
    teamView()
    engine().emit(position(10), lead(10))
    key('Space')
    engine().emit(position(11), lead(11))
    expect([slot(), sent()]).toEqual(['#12', [9]])
  })

  it('팝업에서 크게 건너뛴 뒤 앞당긴 줄이 떠 있으면 버튼에 보낼 줄 번호를 적는다', () => {
    start()
    press('자동')
    engine().emit(position(6))
    expect(text('.pp-resume')).toBe('지금 줄부터 이어가기')
    engine().emit(lead(6))
    press('#6부터 이어가기')
    expect(sent()).toEqual([6])
  })
})

describe('들은 줄로 하는 것', () => {
  it('앞당긴 줄이 떠 있을 때 끊겼다 붙으면 들은 줄부터 이어 열고, 아직 안 한 줄은 안 나간다', () => {
    start()
    press('자동')
    engine().emit(position(3), lead(3))
    engine().drop()
    wait(1000)
    engine().open()
    expect(engine().sentOf('session.start')).toMatchObject([{ resume: true, resume_cue_id: 3 }])
    engine().emit(position(3, { confidence: 1 })) // 엔진은 이어 연 줄을 확실한 위치로 답한다
    expect(engine().sentOf('cue.send')).toEqual([])
  })

  it('끊겼다 붙으며 닫는 이탈의 복귀 줄도 들은 줄이다', () => {
    start()
    teamView()
    engine().emit(position(3), lead(3), alert('adlib', T0))
    engine().drop()
    wait(1000)
    engine().open()
    expect(text('.timeline-list')).toContain('→ #3')
  })

  it('애드리브에는 앞당긴 줄이 아니라 마지막으로 확실했던 줄이 붙는다', () => {
    start()
    engine().emit(position(3), lead(3), lead(3, 0.9, '어머 고양이가 지나가네'), alert('adlib', T0 - 1))
    press(/^송출/)
    const [sent] = engine().sentOf('subtitle.send')
    expect(sent.text).toContain('창문을 닫을까')
    expect(sent.text).not.toContain('아니 조금만')
  })
})

/** 회차 하나에서 일어나는 일. lead = 엔진이 다음 줄을 앞당김 (끈 엔진에서는 아무 일 없음) */
type Step = { heard: number; confidence: number } | 'lead' | 'alert' | 'return' | 'drop' | 'stall' | 'ack'

/** 씨앗으로 만드는 회차: 앞으로 가다가 가끔 건너뛰고, 되돌아가고, 불확실해지고, 이탈하고, 끊긴다 */
function makeShow(seed: number): Step[] {
  let x = seed
  const random = () => (x = (x * 48271) % 2147483647) / 2147483647
  const lines = CUES.filter((c) => c.type === 'dialogue' || c.type === 'lyric').map((c) => c.id)
  let at = 0
  return Array.from({ length: 40 }, (): Step => {
    const r = random()
    if (r < 0.4) return 'lead'
    if (r < 0.46) return 'alert'
    if (r < 0.54) return 'return'
    if (r < 0.57) return 'drop'
    if (r < 0.6) return 'stall'
    if (r < 0.7) return 'ack'
    const jump = random()
    at = Math.max(0, Math.min(lines.length - 1, at + (jump < 0.35 ? 0 : jump < 0.8 ? 1 : jump < 0.9 ? 2 : jump < 0.95 ? 4 : -1)))
    return { heard: lines[at], confidence: random() < 0.25 ? 0.5 : 0.9 }
  })
}

/** 그 회차를 흘려 보내고, 저절로 나간 줄과 때 · 자동이 멈춘 까닭 · 이어 연 줄 · 들린 말과 이탈 기록을 모은다 */
function play(steps: Step[], leads: boolean) {
  vi.setSystemTime(T0)
  FakeSocket.all = []
  start()
  press('자동')
  const log: string[] = []
  const seen = new Map<FakeSocket, number>()
  let heard: { id: number; confidence: number } | null = null
  let ahead = false
  let shown = 0
  let since: number | null = null
  let answered = 0
  const emit = (...msgs: ServerMessage[]) => engine().emit(...msgs)
  const note = () => {
    const ws = engine()
    const from = seen.get(ws) ?? 0
    for (const m of ws.sent.slice(from)) {
      if (m instanceof ArrayBuffer) continue
      if (m.type === 'cue.send') log.push(`${Date.now() - T0} 송출 #${m.cue_id} ${m.auto}`)
      if (m.type === 'session.start') log.push(`${Date.now() - T0} 이어 엶 #${m.resume_cue_id}`)
    }
    seen.set(ws, ws.sent.length)
    // 앞당긴 줄이 떠 있으면 버튼에 '지금 줄' 대신 들은 줄의 번호가 적힌다 (보내는 줄은 같음)
    log.push(`${Date.now() - T0} ${text('.pp-mode-note') || text('.pp-resume').replace(`#${heard?.id}`, '지금 줄')}`)
  }
  steps.forEach((step, i) => {
    if (step === 'lead') {
      // 엔진과 같은 규칙: 확실한 줄에서, 알림이 없을 때, 바로 다음 줄이 대사 · 가사일 때만
      const next = heard && CUES.find((c) => c.id === heard!.id + 1)
      if (heard && next && since === null && heard.confidence > 0.5 && (next.type === 'dialogue' || next.type === 'lyric') && !ahead && leads) {
        ahead = true
        shown++
        emit(lead(heard.id, heard.confidence))
      }
    } else if (step === 'alert' && since === null) emit(alert('adlib', (since = Date.now())))
    else if (step === 'return' && since !== null && heard) {
      emit(alert('adlib', since, heard.id))
      since = null
    } else if (step === 'drop') {
      engine().drop()
      wait(1000)
      engine().open()
      since = null
      ahead = false
      const resumed = engine().sentOf('session.start').at(-1)?.resume_cue_id
      if (heard && resumed != null) emit(position((heard = { id: resumed, confidence: 1 }).id, { confidence: 1 }))
    } else if (step === 'stall') wait(3000)
    else if (step === 'ack') {
      for (const m of engine().sentOf('cue.send')) if (m.n !== undefined && m.n > answered) emit({ type: 'send.ack', n: (answered = m.n), sent: i % 3 > 0, ...(i % 3 > 0 ? {} : { why: 'late' as const }) })
    } else if (typeof step === 'object') {
      if (heard?.id !== step.heard) ahead = false
      heard = { id: step.heard, confidence: step.confidence }
      const said = `${i}번째 말`
      emit(ahead ? lead(heard.id, heard.confidence, said) : position(heard.id, { confidence: heard.confidence, transcript: said }))
    }
    note()
    wait(1000)
    emit({ type: 'link.ping', t: i }, { type: 'input.status', audio_level: 0.5, segment: 'dialogue' })
    note()
  })
  teamView()
  fireEvent.click(document.querySelector('.recog-toggle')!)
  const recognized = [...document.querySelectorAll('.recog-list li, .timeline-list li')].map((e) => e.textContent)
  cleanup()
  return { log, recognized, shown }
}

describe('저절로 나가는 줄', () => {
  it.each([1, 2, 3, 4])('앞당기기를 켠 회차와 끈 회차에서 나간 줄 · 때 · 멈춘 까닭 · 이어 연 줄 · 들린 말과 이탈 기록이 모두 같다 (%i)', (seed) => {
    const steps = makeShow(seed * 7919)
    const off = play(steps, false)
    const on = play(steps, true)
    expect(on.log).toEqual(off.log)
    expect(on.recognized).toEqual(off.recognized)
    // 빈 것끼리 견주지 않게
    expect(on.shown).toBeGreaterThan(1)
    expect(off.log.filter((l) => l.includes('송출')).length).toBeGreaterThan(1)
    expect(off.recognized.length).toBeGreaterThan(5)
  }, 20_000) // 회차를 두 번 흘려 보내느라 3 ~ 4초 걸림. 바쁜 컴퓨터에서 기본 제한(5초)을 넘긴 적이 있음
})
