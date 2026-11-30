// 관객 휴대폰 자막 미리보기. 오퍼레이터가 마지막으로 송출한 것(대본 큐 또는 애드리브 임시 자막)을
// 관객이 보게 될 모양 그대로 작게 보여 준다. 오롯플래닛 관객 화면은 신호 하나에 한 줄만 띄우고,
// 암전 줄을 송출하면 화면을 끈다(blackout 신호). '관객 화면 비우기'도 같은 신호로 화면을 끈다
// (잘못 보낸 줄을 바로 내리거나 비상일 때. 다음 송출부터 다시 보임).

import type { Cue } from '../cues'

interface Props {
  cue: Cue | undefined
  /** 오퍼레이터가 송출한 애드리브 임시 자막. 있으면 대본 자막 대신 보여 준다 */
  temp?: string
  /** 마지막 송출 뒤에 '관객 화면 비우기'를 누름 */
  cleared?: boolean
  /** 관객 화면 비우기 */
  onClear?: () => void
}

/** 배리어프리 자막 형식: 대사는 [화자], 가사는 ♪로 감싼다. 음향 · 안내는 그대로 */
function subtitle(cue: Cue): string {
  if (cue.type === 'dialogue') return cue.speaker ? `[${cue.speaker}] ${cue.text}` : cue.text
  if (cue.type === 'lyric') {
    const body = cue.text.replace(/^♪\s*/, '').replace(/\s*♪$/, '')
    return `♪ ${body} ♪`
  }
  return cue.text
}

/** 실제 관객 화면(11/13 현장 체험)처럼 대사 · 가사는 흰색, 상황 설명(음향)은 주황색 */
const tone = (cue: Cue) => (cue.type === 'sound' ? 'phone-desc' : undefined)

export function PhonePreview({ cue, temp, cleared = false, onClear }: Props) {
  const off = cleared || (!temp && cue?.type === 'blackout')
  return (
    <section className="phone-wrap" aria-label="관객 휴대폰 자막 미리보기">
      <div className="phone-head">
        <h2>관객 휴대폰 미리보기</h2>
        {onClear ? (
          <button
            className="ghost small phone-clear"
            onClick={onClear}
            disabled={cleared}
            title="관객 화면을 바로 비움 (화면 끄기 신호). 잘못 보낸 줄을 내리거나 비상일 때. 다음 송출부터 다시 보임"
          >
            관객 화면 비우기
          </button>
        ) : (
          <span className="muted small">송출된 자막</span>
        )}
      </div>
      <div className="phone">
        <div className="phone-screen">
          {off ? null : temp ? (
            <p className="phone-sub">{temp}</p>
          ) : (
            <p className="phone-sub">{cue ? <span className={tone(cue)}>{subtitle(cue)}</span> : '…'}</p>
          )}
        </div>
      </div>
      {temp && !off && <p className="phone-temp">지금 보이는 것: 애드리브 임시 자막 (오퍼레이터 송출)</p>}
      {off && <p className="phone-temp">지금 보이는 것: 꺼진 화면 ({cleared ? '관객 화면 비우기' : '암전'})</p>}
    </section>
  )
}
