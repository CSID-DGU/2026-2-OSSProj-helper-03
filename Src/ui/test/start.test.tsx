// 시작 화면 (src/StartPanel.tsx): 대본 파일 고르기, 시작 버튼이 꺼지는 때, 접속 코드

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import App from '../src/App'
import { CUE_FILE_MAX, CUE_LINE_MAX } from '../src/cues'
import { FakeSocket } from './fakeSocket'
import { rememberShow } from './fixtures'

const HEAD = 'id,order,type,speaker,text\n'
const go = () => screen.getByRole<HTMLButtonElement>('button', { name: '시작' })
const file = () => screen.getByLabelText<HTMLInputElement>('대본 파일')
const status = () => file().closest('label')!.nextElementSibling!.textContent
const pick = async (name: string, content: BlobPart) => {
  await act(async () => {
    fireEvent.change(file(), { target: { files: [new File([content], name)] } })
    await new Promise((r) => setTimeout(r, 20)) // 파일은 뒤에서 읽는다
  })
}
const started = () => FakeSocket.last.sentOf('session.start').map((m) => [m.cue_file, m.cue_csv])

beforeEach(() => {
  rememberShow()
  render(<App />)
  FakeSocket.last.open()
})

describe('대본 파일', () => {
  it("한국어 엑셀의 'CSV'(CP949)를 골라도 글자가 깨지지 않고, 엔진에도 읽은 글자로 보낸다", async () => {
    const cp949 = Uint8Array.from([...new TextEncoder().encode(HEAD + '1,1,'), 0xb4, 0xeb, 0xbb, 0xe7, 0x2c, 0xc7, 0xcf, 0xb3, 0xaa, 0x2c, 0xbe, 0xc8, 0xb3, 0xe7])
    await pick('excel.csv', cp949)
    expect(status()).toContain('excel.csv · 1줄')
    fireEvent.click(go())
    expect(started()).toEqual([['excel.csv', `${HEAD}1,1,대사,하나,안녕`]])
  })
})

describe('틀린 대본 파일', () => {
  it.each([
    ['열이 다른 CSV', 'number,line\n1,안녕', '필요한 열이 없습니다'],
    ['빈 파일', '', '빈 파일입니다'],
    ['깨진 JSON', '{"contents": [', '읽을 수 없습니다'],
    ['따옴표가 빠져 뒤가 한 칸에 들어간 CSV', `${HEAD}7,1,대사,하나,"안녕\n${'8,2,대사,두리,반가워\n'.repeat(CUE_LINE_MAX / 10)}`, '#7 줄이 너무 깁니다 (1,000글자까지)'],
    ['너무 큰 파일', `${HEAD}1,1,대사,하나,${'가'.repeat(CUE_FILE_MAX)}`, '파일이 너무 큽니다 (60만 글자까지)'],
  ])('%s: 까닭을 보여 주고, 앞에 고른 대본으로 시작되지 않는다', async (_, content, why) => {
    expect(go().disabled).toBe(false)
    await pick('wrong.csv', content)
    expect(status()).toContain('wrong.csv: ')
    expect(status()).toContain(why)
    expect(go().disabled).toBe(true)
    fireEvent.click(go())
    expect(started()).toEqual([])

    await pick('right.csv', `${HEAD}1,1,대사,하나,안녕`)
    expect(status()).toContain('right.csv · 1줄')
    expect(go().disabled).toBe(false)
  })

  it('파일을 못 찾겠으면 샘플 대본으로 빠져나올 수 있다', async () => {
    await pick('wrong.csv', '')
    fireEvent.click(screen.getByRole('button', { name: '샘플 대본으로' }))
    expect(status()).toBe('sample_cues.csv · 30줄')
    expect(go().disabled).toBe(false)
  })

  it('고쳐서 저장한 같은 이름의 파일을 다시 고를 수 있게, 누를 때 칸을 비운다', () => {
    let value = 'wrong.csv'
    Object.defineProperty(file(), 'value', { get: () => value, set: (v) => (value = v) })
    fireEvent.click(file())
    expect(value).toBe('')
  })
})

describe('시작 버튼이 꺼진 까닭', () => {
  const why = () => document.getElementById(go().getAttribute('aria-describedby') ?? '')?.textContent ?? null

  it('누를 수 있으면 아무 말도 없다', () => {
    expect(go().disabled).toBe(false)
    expect(why()).toBeNull()
  })

  it('공연 이름, 대본 파일, 녹음 파일 가운데 빠진 것을 알려 준다', async () => {
    const name = screen.getByLabelText('공연 이름')
    fireEvent.change(name, { target: { value: '  ' } })
    expect([go().disabled, why()]).toEqual([true, '공연 이름을 적어 주세요'])
    fireEvent.change(name, { target: { value: '시험 공연' } })

    await pick('wrong.csv', '')
    expect([go().disabled, why()]).toEqual([true, '대본 파일을 다시 골라 주세요'])
    fireEvent.click(screen.getByRole('button', { name: '샘플 대본으로' }))

    fireEvent.click(screen.getByLabelText(/^내 녹음 파일/))
    expect([go().disabled, why()]).toEqual([true, "아래 '시험용 설정'에서 녹음 파일을 골라 주세요"])
    fireEvent.change(screen.getByLabelText('녹음 파일'), { target: { files: [new File(['x'], 'a.wav')] } })
    expect([go().disabled, why()]).toEqual([false, null])
  })

  it('제목 줄만 있는 CSV 는 0줄로 열지 않고 알려 준다', async () => {
    await pick('head.csv', HEAD)
    expect(status()).toContain('head.csv: 대본 줄이 없습니다')
    expect(go().disabled).toBe(true)
  })

  it('엔진과 끊겨 있으면 연결을 기다린다고 알려 준다', () => {
    FakeSocket.last.drop()
    expect([go().disabled, why()]).toEqual([true, '엔진에 연결되면 시작할 수 있어요'])
  })
})

it('지난번 대본을 이제 열 수 없으면 샘플로 조용히 바꾸지 않고 알려 준다', () => {
  cleanup()
  localStorage.setItem('helper.start', JSON.stringify({ name: '시험 공연', cueFile: 'old.csv', csv: `${HEAD}1,1,대사,,응\n1,2,대사,,그래`, input: 'mic' }))
  render(<App />)
  FakeSocket.last.open()
  expect(status()).toContain('old.csv: 3번째 줄: 앞에서 이미 나온 id(1)')
  expect(screen.getByLabelText<HTMLInputElement>('공연 이름').value).toBe('시험 공연')
  expect(go().disabled).toBe(true)
})

describe('접속 코드', () => {
  const DENIED = 4401 // 엔진이 코드가 틀릴 때 닫는 번호
  const label = () => document.querySelector('.conn')!.textContent
  const connect = (code: string) => {
    fireEvent.change(screen.getByLabelText('접속 코드'), { target: { value: code } })
    fireEvent.click(screen.getByRole('button', { name: '연결' }))
  }
  beforeEach(() => FakeSocket.last.drop(DENIED))

  it("넣기 전에는 '맞지 않음'이 아니라 넣으라고 한다", () => {
    expect(label()).toBe('● 접속 코드가 필요함')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('틀리면 맞지 않는다고 하고, 같은 코드로 다시 눌러도 다시 확인한다', () => {
    connect('abc')
    expect(FakeSocket.all).toHaveLength(2)
    expect(FakeSocket.last.url).toContain('code=abc')
    expect(label()).toBe('● 엔진 연결 중')
    FakeSocket.last.drop(DENIED)
    expect(label()).toBe('● 접속 코드가 맞지 않음')
    expect(screen.getByRole('alert').textContent).toBe('접속 코드가 맞지 않아요. 다시 확인해 주세요')

    connect('abc')
    expect(FakeSocket.all).toHaveLength(3)
    expect(screen.queryByRole('alert')).toBeNull() // 확인하는 동안 사라졌다가
    FakeSocket.last.drop(DENIED)
    expect(screen.getByRole('alert')).toBeTruthy() // 다시 뜸
  })

  it('맞는 코드로 연결된 뒤 또 눌러도 연결을 끊지 않는다', () => {
    connect('abc')
    FakeSocket.last.drop(DENIED)
    connect('right')
    FakeSocket.last.open()
    expect(label()).toBe('● 엔진 연결됨')
    expect(go().disabled).toBe(false)
    expect(FakeSocket.all).toHaveLength(3)
  })
})
