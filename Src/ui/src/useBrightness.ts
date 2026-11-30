// 화면 밝기 (어두운 공연장용). 0 (가장 어둡게) ~ 1 (원래 밝기). 고른 값은 브라우저에 기억한다.

import { useEffect, useState } from 'react'

const STORAGE_KEY = 'helper.brightness'

const clamp = (value: number) => Math.min(1, Math.max(0, value))

function load(): number {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const saved = raw === null || raw === '' ? Number.NaN : Number(raw)
    return Number.isFinite(saved) ? clamp(saved) : 1
  } catch {
    return 1
  }
}

export function useBrightness() {
  const [level, setLevel] = useState(load)

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, String(level))
    } catch {
      // 저장이 막혀 있으면 이번 회차에만 적용
    }
  }, [level])

  const set = (value: number) => setLevel(clamp(value))

  return { level, set }
}
