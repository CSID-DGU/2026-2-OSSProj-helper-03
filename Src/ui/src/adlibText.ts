// 애드리브 자막 글자 (12/3 사회혁신가 피드백).
// 애드리브를 송출하면 관객 화면에 원래 대사를 위에, 애드리브 대사를 아래 줄에 함께 띄운다.
//   [강] 너 나 좋다고 할 때 뭐라고 했어?
//   뭐라고 했냐고!
// 관객에게는 애드리브 표시 없이 대사만 보이고, 오퍼레이터 화면에서만 애드리브 줄을 파란색으로 구별한다.

import type { Cue } from './cues'
import { subtitleText } from './subtitleText'

/** 인물 이름 칸: 애드리브를 고칠 때 맨 앞 [ ] 안에 커서를 둬서 이름을 바로 쓰게 한다 (대사 자막의 [화자] 형식과 같음) */
export const NAME_SLOT = '[] '

/** 비워 둔 이름 칸을 지우고 앞뒤 공백을 정리 */
export function cleanAdlib(text: string): string {
  return text.replace(/^\s*\[\s*\]\s*/, '').trim()
}

/** 관객 화면에 나갈 글자. anchor(애드리브 앞의 원래 대사)가 있으면 그 줄 아래에 애드리브 대사를 붙인다 */
export function adlibSubtitle(adlib: string, anchor?: Cue): string {
  const line = cleanAdlib(adlib)
  return anchor ? `${subtitleText(anchor)}\n${line}` : line
}
