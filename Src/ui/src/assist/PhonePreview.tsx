// 관객 휴대폰 자막 미리보기. 오퍼레이터가 마지막으로 송출한 것(대본 큐 또는 애드리브 임시 자막)을
// 관객이 보게 될 모양 그대로 작게 보여 준다. 노래 가사는 3 ~ 4줄 묶음을 한 번에. 오롯플래닛 관객 화면은 신호 하나에 한 큐만 띄우고,
// 암전 줄을 송출하면 화면을 끈다(blackout 신호). '관객 화면 비우기'도 같은 신호로 화면을 끈다
// (잘못 보낸 줄을 바로 내리거나 비상일 때. 다음 송출부터 다시 보임).

import { useState } from 'react'
import type { Cue } from '../cues'
import { SubtitleLines } from '../SubtitleLines'
import { blockText, subtitleTone } from '../subtitleText'

interface Props {
  /** 마지막으로 송출한 대본 큐 (가사면 그 묶음 줄들, 없으면 빈 목록) */
  cues: Cue[]
  /** 오퍼레이터가 송출한 애드리브 임시 자막. 있으면 대본 자막 대신 보여 준다 */
  temp?: string
  /** 마지막 송출 뒤에 '관객 화면 비우기'를 누름 */
  cleared?: boolean
  /** 관객 화면 비우기 */
  onClear?: () => void
}

const tone = (cue: Cue) => (subtitleTone(cue) === 'desc' ? 'phone-desc' : undefined)

/** 관객 휴대폰 자막 화면 주소 (이 화면 주소에 ?view=audience. 접속 코드는 붙이지 않음) */
const audienceUrl = () => `${window.location.origin}${window.location.pathname}?view=audience`

export function PhonePreview({ cues, temp, cleared = false, onClear }: Props) {
  const cue = cues[0] as Cue | undefined
  const off = cleared || (!temp && cue?.type === 'blackout')
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(audienceUrl())
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // 복사가 막혀 있으면 주소를 보고 직접 옮김
    }
  }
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
            <p className="phone-sub">
              {cue ? (
                <span className={tone(cue)}>
                  <SubtitleLines text={blockText(cues)} />
                </span>
              ) : (
                '…'
              )}
            </p>
          )}
        </div>
      </div>
      {temp && !off && <p className="phone-temp">지금 보이는 것: 애드리브 임시 자막 (오퍼레이터 송출)</p>}
      {off && <p className="phone-temp">지금 보이는 것: 꺼진 화면 ({cleared ? '관객 화면 비우기' : '암전'})</p>}
      <p className="phone-link">
        관객 휴대폰 주소{' '}
        <a href={audienceUrl()} target="_blank" rel="noreferrer">
          {audienceUrl().replace(/^https?:\/\//, '')}
        </a>{' '}
        <button className="ghost small" onClick={copy}>
          {copied ? '복사됨' : '복사'}
        </button>
      </p>
    </section>
  )
}
