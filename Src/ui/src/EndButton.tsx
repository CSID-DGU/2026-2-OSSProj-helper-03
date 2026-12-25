// '회차 종료' 버튼 (팝업 · 팀 화면). 끝내면 그 회차로 돌아올 수 없어서 한 번 더 눌러야 끝난다.
// 대화 상자는 공연 중에 화면을 가리고 단축키를 막아서 쓰지 않는다. 누른 뒤에도 버튼 폭은 그대로라 옆 버튼이 밀리거나 이 버튼이 다음 줄로 내려가지 않는다.

import { useEffect, useState, type MouseEvent } from 'react'

/** 이 시간 안에 다시 안 누르면 처음으로 돌아간다 */
const ARMED_MS = 4000
/** 실수로 연달아 누른 것은 확인으로 보지 않는다. 마지막으로 누른 때부터 센다 (처음부터 세면 네다섯 번 연달아 누를 때 끝났음, QA 12/23) */
const DOUBLE_CLICK_MS = 500

export function EndButton({ className, onEnd }: { className: string; onEnd: () => void }) {
  /** 마지막으로 누른 시각 */
  const [armedAt, setArmedAt] = useState<number | null>(null)
  /** 처음 눌렀을 때의 버튼 폭 */
  const [width, setWidth] = useState(0)

  useEffect(() => {
    if (armedAt === null) return
    const timer = setTimeout(() => setArmedAt(null), ARMED_MS)
    return () => clearTimeout(timer)
  }, [armedAt])

  const press = (e: MouseEvent<HTMLButtonElement>) => {
    // 마우스로 눌렀으면 초점을 뺀다: 실수로 누른 뒤 친 Enter · Space 가 종료를 누르지 않게
    if (e.detail > 0) e.currentTarget.blur()
    const since = armedAt === null ? Infinity : Date.now() - armedAt // 가려진 창은 타이머가 늦게 돌아서 시각으로도 봄
    if (since >= DOUBLE_CLICK_MS && since <= ARMED_MS) {
      onEnd()
      return
    }
    if (armedAt === null) setWidth(e.currentTarget.getBoundingClientRect().width)
    setArmedAt(Date.now())
  }

  return (
    <button
      type="button"
      className={`${className}${armedAt === null ? '' : ' end-armed'}`}
      style={armedAt === null ? undefined : { width }}
      onClick={press}
      onKeyDown={(e) => e.repeat && e.preventDefault()}
      title={armedAt === null ? '회차를 끝냅니다 (한 번 더 눌러야 끝남)' : '한 번 더 누르면 회차가 끝납니다'}
    >
      {armedAt === null ? '회차 종료' : '정말 종료?'}
    </button>
  )
}
