// 오퍼레이터 화면의 애드리브 자막: 원래 대사 아래 애드리브 줄을 파란색으로 구별한다.
// 관객에게는 색 구별 없이 대사만 나간다 (adlibText.ts).

import { cleanAdlib } from '../adlibText'
import type { Cue } from '../cues'
import { subtitleText } from '../subtitleText'

export function AdlibLines({ anchor, adlib }: { anchor?: Cue; adlib: string }) {
  return (
    <>
      {anchor && <span className="sub-line">{subtitleText(anchor)}</span>}
      <span className="sub-line pp-adlib-line">{cleanAdlib(adlib)}</span>
    </>
  )
}
