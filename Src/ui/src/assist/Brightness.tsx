// 화면 밝기 (어두운 공연장에서 눈부시지 않게). 막대로 0% (가장 어둡게) ~ 100% (원래 밝기)를 고른다.
// 화면 전체 위에 검은 막을 덮어 어둡게 한다 (클릭은 그대로 통과). 0%에서도 화면이 다 꺼지지 않게 BRIGHTNESS_MIN_VISIBLE 만큼 남긴다.

import { BRIGHTNESS_MIN_VISIBLE, BRIGHTNESS_STEP } from '../settings'

export function BrightnessSlider({ level, onChange }: { level: number; onChange: (level: number) => void }) {
  const percent = Math.round(level * 100)
  return (
    <label className="brightness" title="화면 밝기. 0%는 가장 어둡게(화면은 꺼지지 않음), 100%는 원래 밝기">
      <span>밝기</span>
      <input
        type="range"
        min={0}
        max={100}
        step={Math.round(BRIGHTNESS_STEP * 100)}
        value={percent}
        aria-valuetext={`${percent}%`}
        onChange={(e) => onChange(Number(e.target.value) / 100)}
        // 마우스로 옮긴 뒤 막대에 초점이 남으면 ↑ ↓ 가 송출 단축키로 안 쓰이므로 놓는 순간 초점을 뺀다
        onPointerUp={(e) => e.currentTarget.blur()}
      />
      <span className="brightness-value">{percent}%</span>
    </label>
  )
}

/** 화면 전체를 덮는 검은 막. level = 밝기 막대 값 (0 ~ 1) */
export function DimLayer({ level }: { level: number }) {
  const visible = BRIGHTNESS_MIN_VISIBLE + (1 - BRIGHTNESS_MIN_VISIBLE) * level
  if (visible >= 1) return null
  return <div className="dim" style={{ opacity: 1 - visible }} aria-hidden />
}
