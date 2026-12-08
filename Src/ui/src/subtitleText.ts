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

/** 노래 가사는 이만큼까지 한 화면에 함께 띄운다 (12/3 회의: 오롯플래닛 자막은 노래 한 큐에 4줄) */
export const SONG_BLOCK_MAX = 4

/**
 * id 가 든 가사 묶음 (대본 순서). 이어진 가사 줄을 3 ~ 4줄씩 고르게 나눈다: 5줄은 3 · 2, 6줄은 3 · 3, 7줄은 4 · 3.
 * 가사가 아니면 그 줄 하나, 없는 번호면 빈 목록. 엔진(server/audience.py song_block)도 같은 규칙
 */
export function songBlock(cues: Cue[], id: number): Cue[] {
  const at = cues.findIndex((c) => c.id === id)
  if (at < 0) return []
  if (cues[at].type !== 'lyric') return [cues[at]]
  let start = at
  while (start > 0 && cues[start - 1].type === 'lyric') start--
  let end = at + 1
  while (end < cues.length && cues[end].type === 'lyric') end++
  const n = end - start
  const count = Math.ceil(n / SONG_BLOCK_MAX)
  const base = Math.floor(n / count)
  const extra = n % count
  for (let b = 0, s = start; b < count; b++) {
    const size = base + (b < extra ? 1 : 0)
    if (at < s + size) return cues.slice(s, s + size)
    s += size
  }
  return [cues[at]]
}

/** 관객 화면 글자 여러 줄 (가사 묶음): 줄마다 ♪ 로 감싸 줄바꿈으로 잇는다 */
export const blockText = (block: Cue[]): string => block.map(subtitleText).join('\n')
