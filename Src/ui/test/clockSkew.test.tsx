// 엔진과 화면이 다른 컴퓨터라 시계가 달라도 애드리브 칸에 같은 말이 모이는지 (배포본, 공연장 노트북 두 대).
// 이탈 알림의 since 는 엔진 시계, 인식 글자를 받은 시각은 화면 시계다. elapsed_ms(시작한 지 몇 ms)가 있으면 그것으로 맞춘다

import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { FakeSocket } from './fakeSocket'
import { alert, position, rememberShow } from './fixtures'

const T0 = 1_000_000
const LINES = ['오늘은 바람이 많이 부네', '창문을 닫을까']
const ADLIB = ['아니 그런데 화분이 어디 갔지', '화분이 어디 갔지 분명 여기 뒀는데', '분명 여기 뒀는데 고양이가 그랬나']

const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms))
const engine = () => FakeSocket.last

/** 배포본 간격(1초마다)으로 대사 둘 → 애드리브 셋. 애드리브 둘째 말에 알림이 온다. skew = 화면 시계 - 엔진 시계 */
function play(skew: number, elapsed: boolean, alertLate = 0) {
  LINES.forEach((transcript, i) => {
    wait(1000)
    engine().emit(position(i + 2, { transcript }))
  })
  wait(1000)
  const startedAt = Date.now() - 60 // 60ms 걸려 닿음
  engine().emit(position(3, { transcript: ADLIB[0] }))
  wait(1000)
  engine().emit(position(3, { transcript: ADLIB[1] }))
  wait(alertLate)
  engine().emit({ ...alert('adlib', startedAt - skew), ...(elapsed && { elapsed_ms: 1000 }) })
  wait(1000 - alertLate)
  engine().emit(position(3, { transcript: ADLIB[2] }))
}
/** 팝업 카드의 들린 말 후보 (카드 아래 미리보기에는 원래 대사도 나와서 후보만 본다) */
const popup = () => screen.queryByLabelText('들린 말 후보')?.textContent ?? ''
const team = () => screen.getByPlaceholderText<HTMLTextAreaElement>('이탈 뒤 들린 말이 여기에 모입니다').value

beforeEach(() => {
  vi.useFakeTimers({ now: T0 })
  rememberShow()
  render(<App />)
  engine().open()
  fireEvent.click(screen.getByRole('button', { name: '시작' }))
})

describe('시계가 달라도 같은 말이 모인다', () => {
  it.each([-5000, -2000, -500, -200, 0, 200, 800, 1500, 3000, 5000])('화면 시계 %i ms', (skew) => {
    play(skew, true)
    for (const text of ['화분이 어디 갔지', '고양이가 그랬나']) expect(popup()).toContain(text)
    expect(popup()).not.toContain('창문을 닫을까')
    fireEvent.click(screen.getByRole('button', { name: '팀 화면' }))
    expect(team()).toBe('아니 그런데 화분이 어디 갔지 분명 여기 뒀는데 고양이가 그랬나')
    expect(screen.getByText(/경과 2초/)).toBeTruthy()
    expect(screen.getByText('진행 중 2초')).toBeTruthy()
  })

  it('알림이 인식 글자보다 0.2초 더 걸려 닿아도 첫 말이 빠지지 않는다', () => {
    play(0, true, 200)
    expect(popup()).toContain('아니 그런데 화분이')
    expect(popup()).not.toContain('창문을 닫을까')
  })

  it('복귀하면 돌아온 줄은 빼고 걸린 시간을 보여 준다', () => {
    play(-3000, true)
    wait(1000)
    const since = T0 + 3000 - 60 + 3000
    engine().emit(position(4, { transcript: '아니 조금만 더 열어 두자' }), { ...alert('adlib', since, 4), elapsed_ms: 3000 })
    expect(popup()).toContain('아니 그런데 화분이')
    expect(popup()).not.toContain('조금만 더 열어')
    fireEvent.click(screen.getByRole('button', { name: '팀 화면' }))
    expect(screen.getByText(/이탈 3초/)).toBeTruthy()
  })

  it('elapsed_ms 가 없는 엔진이면 예전처럼 since 를 그대로 쓴다', () => {
    play(0, false)
    expect(popup()).toContain('아니 그런데 화분이')
    expect(popup()).not.toContain('창문을 닫을까')
  })
})
