// 관객 QR 창 (src/AudienceQr.tsx)

import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import App from '../src/App'

const dialog = () => screen.queryByRole('dialog', { name: '관객 자막 화면 QR' })

it('시작 화면에서 열어도 React 경고(<p> 안의 <h2> · <div>)가 없다', () => {
  const error = vi.spyOn(console, 'error').mockImplementation(() => {})
  render(<App />)
  fireEvent.click(screen.getByRole('button', { name: '관객 QR', hidden: true }))
  expect(dialog()).toBeTruthy()
  expect(error).not.toHaveBeenCalled()
})
