// 관객 QR 창 (src/AudienceQr.tsx)

import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../src/App'
import { onlyThisComputer } from '../src/audienceLink'
import { FakeSocket } from './fakeSocket'
import { position, rememberShow } from './fixtures'

const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
const dialog = () => screen.queryByRole('dialog', { name: '관객 자막 화면 QR' })

it('시작 화면에서 열어도 React 경고(<p> 안의 <h2> · <div>)가 없다', () => {
  const error = vi.spyOn(console, 'error').mockImplementation(() => {})
  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: '관객 QR', hidden: true }))
  expect(dialog()).toBeTruthy()
  expect(error).not.toHaveBeenCalled()
})

describe('팝업을 따로 띄웠을 때', () => {
  /** 따로 띄운 창 대신 쓰는 빈 창 (같은 주소의 iframe) */
  let popout: Window
  const inPopout = () => within(popout.document.body)
  const popoutDialog = () => inPopout().queryByRole('dialog', { name: '관객 자막 화면 QR' })
  const sent = () => FakeSocket.last.sentOf('cue.send').map((m) => m.cue_id)

  beforeEach(() => {
    const frame = document.body.appendChild(document.createElement('iframe'))
    popout = frame.contentWindow!
    popout.close = () => {}
    vi.spyOn(window, 'open').mockReturnValue(popout)
    rememberShow()
    render(<App />)
    FakeSocket.last.open()
    press('시작')
    FakeSocket.last.emit(position(3))
    press('같이 보기')
    fireEvent.click(inPopout().getByRole('button', { name: '관객 QR' }))
    expect(popoutDialog()).toBeTruthy()
    return () => frame.remove()
  })

  it('그 창에서 Esc 로 닫히고, 떠 있는 동안에도 원래 창의 송출은 된다', () => {
    fireEvent.keyDown(document.body, { code: 'ArrowDown', key: 'ArrowDown' })
    expect(sent()).toEqual([1]) // 보낸 줄이 없으면 ↓ 는 첫 줄
    fireEvent.keyDown(popout.document.body, { key: 'Escape' })
    expect(popoutDialog()).toBeNull()
  })

  it('QR 을 띄운 채 그 창을 닫으면 QR 도 닫혀서, 보이지 않는 QR 이 원래 창의 단축키를 막지 않는다', () => {
    act(() => void popout.dispatchEvent(new Event('pagehide')))
    expect(document.querySelector('.qr-card')).toBeNull()
    fireEvent.keyDown(document.body, { code: 'ArrowDown', key: 'ArrowDown' })
    expect(sent()).toEqual([1]) // 보낸 줄이 없으면 ↓ 는 첫 줄
  })
})

it('원래 창에서 띄우면 전처럼 단축키 송출을 막고 Esc 로 닫힌다', () => {
  rememberShow()
  render(<App />)
  FakeSocket.last.open()
  press('시작')
  FakeSocket.last.emit(position(3))
  press('팀 화면')
  press('관객 QR')
  fireEvent.keyDown(document.body, { code: 'ArrowDown', key: 'ArrowDown' })
  expect(FakeSocket.last.sentOf('cue.send')).toEqual([])
  fireEvent.keyDown(document.body, { key: 'Escape' })
  expect(dialog()).toBeNull()
  fireEvent.keyDown(document.body, { code: 'ArrowDown', key: 'ArrowDown' })
  expect(FakeSocket.last.sentOf('cue.send')).toHaveLength(1)
})

it('이 컴퓨터에서만 열리는 주소(localhost)면 휴대폰으로 못 연다고 알려 준다', () => {
  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: '관객 QR', hidden: true }))
  expect(dialog()!.textContent).toContain('이 컴퓨터에서만 열려요') // 시험의 주소도 localhost
  for (const hostname of ['localhost', '127.0.0.1', '[::1]']) expect(onlyThisComputer({ hostname })).toBe(true)
  for (const hostname of ['helper.example', '192.168.0.10', 'localhost.example']) expect(onlyThisComputer({ hostname })).toBe(false)
})
