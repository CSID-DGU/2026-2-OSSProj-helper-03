// 시험마다 화면 · 저장소 · 가짜 시계를 비우고, WebSocket 은 가짜로 바꾼다 (시험이 실제 엔진에 붙지 않게)

import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'
import { FakeSocket } from './fakeSocket'

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  FakeSocket.all = []
  vi.stubGlobal('WebSocket', FakeSocket)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
