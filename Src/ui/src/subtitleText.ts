// 관객이 보는 자막 글자 (배리어프리 자막 형식). 휴대폰 미리보기와 모의 서버의 관객 화면이 같이 쓴다.
// 엔진(server/audience.py subtitle_text)도 같은 규칙: 대사는 [화자], 가사는 ♪로 감쌈, 음향 · 안내는 그대로.

import type { Cue } from './cues.ts'

export function subtitleText(cue: Cue): string {
  if (cue.type === 'dialogue') return cue.speaker ? `[${cue.speaker}] ${cue.text}` : cue.text
  if (cue.type === 'lyric') {
    const body = cue.text.replace(/^♪\s*/, '').replace(/\s*♪$/, '')
    return `♪ ${body} ♪`
  }
  return cue.text
}

/** 실제 관객 화면(11/13 현장 체험)처럼 대사 · 가사는 흰색(line), 상황 설명(음향)은 주황색(desc) */
export const subtitleTone = (cue: Cue): 'line' | 'desc' => (cue.type === 'sound' ? 'desc' : 'line')
