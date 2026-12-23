// 시작 화면 (src/StartPanel.tsx): 대본 파일 고르기, 시작 버튼이 꺼지는 때, 접속 코드

import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import App from '../src/App'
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
