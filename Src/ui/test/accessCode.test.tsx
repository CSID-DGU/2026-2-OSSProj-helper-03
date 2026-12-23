// 주소로 받은 접속 코드(?code=)를 저장하고 주소창에서 지우기 (src/App.tsx initialCode)

import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../src/App'
import { audienceUrl } from '../src/audienceLink'
import { FakeSocket } from './fakeSocket'
import { rememberShow } from './fixtures'

const address = () => window.location.pathname + window.location.search + window.location.hash
const visit = (path: string) => window.history.replaceState(null, '', path)
/** 화면이 엔진에 붙을 때 쓴 코드 */
const used = () => new URL(FakeSocket.last.url).searchParams.get('code')
/** 새로 고침: 화면은 처음부터, 주소와 저장소는 그대로 */
const refresh = () => {
  cleanup()
  render(<App />)
}

beforeEach(() => rememberShow())
afterEach(() => visit('/'))

it('코드를 저장하고 주소창에서 그것만 지운다. 새로 고쳐도 그 코드로 붙는다', () => {
  visit('/?a=1&code=k%2B3+x&b=2#top')
  render(<App />)
  expect(used()).toBe('k+3 x')
  expect(address()).toBe('/?a=1&b=2#top')
  refresh()
  expect(used()).toBe('k+3 x')
})

it('개발 모드처럼 처음 값을 두 번 만들어도 코드를 잃지 않는다', () => {
  visit('/?code=abc')
  render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
  expect([used(), address()]).toEqual(['abc', '/'])
})

it('주소의 코드가 저장된 코드보다 먼저다. 틀려서 새로 넣으면 새로 고친 뒤에도 새 코드를 쓴다', () => {
  localStorage.setItem('helper.code', 'old')
  visit('/?code=wrong')
  render(<App />)
  expect(used()).toBe('wrong')
  FakeSocket.last.drop(4401)
  fireEvent.change(screen.getByLabelText('접속 코드'), { target: { value: 'right' } })
  fireEvent.click(screen.getByRole('button', { name: '연결' }))
  expect(used()).toBe('right')
  refresh() // 예전에는 주소의 틀린 코드로 되돌아갔음
  expect(used()).toBe('right')
})

it("'작은 창으로 열기'가 여는 주소와 관객 QR 주소에 코드가 없고, 작은 창도 같은 코드로 붙는다", () => {
  visit('/?code=abc')
  render(<App />)
  FakeSocket.last.open()
  const open = vi.spyOn(window, 'open').mockReturnValue({ focus: () => {} } as Window)
  fireEvent.click(screen.getByRole('button', { name: /작은 창으로 열기/ }))
  const opened = String(open.mock.calls[0][0])
  expect(opened).not.toContain('abc')
  expect(audienceUrl()).not.toContain('abc')
  visit(opened)
  refresh()
  expect(used()).toBe('abc')
})

it('옛 코드가 든 주소를 열어도 저장해 둔 맞는 코드가 남는다. 코드 없는 주소로 다시 열면 그 코드로 붙는다', () => {
  vi.useFakeTimers()
  localStorage.setItem('helper.code', 'right')
  visit('/?code=old')
  render(<App />)
  expect([used(), address()]).toEqual(['old', '/'])
  FakeSocket.last.open() // 엔진은 먼저 받고 나서 틀린 코드면 닫는다
  FakeSocket.last.drop(4401)
  act(() => vi.advanceTimersByTime(5000))
  expect(localStorage.getItem('helper.code')).toBe('right')
  refresh()
  expect(used()).toBe('right')
})

it('주소의 코드는 연결이 이어진 뒤에 저장한다. 그 전에 새로 고쳐도 이 창에서는 그 코드를 쓴다', () => {
  vi.useFakeTimers()
  localStorage.setItem('helper.code', 'before')
  visit('/?code=new')
  render(<App />)
  FakeSocket.last.drop() // 엔진이 아직 안 켜짐
  refresh()
  expect([used(), localStorage.getItem('helper.code')]).toEqual(['new', 'before'])
  FakeSocket.last.open()
  act(() => vi.advanceTimersByTime(1000))
  expect([localStorage.getItem('helper.code'), sessionStorage.getItem('helper.code')]).toEqual(['new', null])
})

it('저장이 막힌 브라우저에서는 새로 고칠 때 코드를 잃지 않게 주소에 둔다', () => {
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new DOMException('막힘', 'SecurityError')
  })
  visit('/?code=abc')
  render(<App />)
  expect([used(), address()]).toEqual(['abc', '/?code=abc'])
  refresh()
  expect(used()).toBe('abc')
})
