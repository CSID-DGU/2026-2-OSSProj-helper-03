// 시험용 대본과 엔진 메시지. 대사는 전부 지어낸 것 (실제 공연 대본은 저장소에 넣지 않음)

import type { Cue, CueType } from '../src/cues'
import type { DeviationAlert, DeviationType, PositionUpdate } from '../src/protocol'
import type { EngineState } from '../src/useEngine'

export const cue = (id: number, type: CueType, text: string, speaker = ''): Cue => ({ id, order: id, type, speaker, text })

/** 열두 줄 대본: 안내, 대사 여섯, 음향, 가사 셋, 대사 */
export const CUES: Cue[] = [
  cue(1, 'notice', '곧 시작합니다'),
  cue(2, 'dialogue', '오늘은 바람이 많이 부네', '하나'),
  cue(3, 'dialogue', '창문을 닫을까', '두리'),
  cue(4, 'dialogue', '아니 조금만 더 열어 두자', '하나'),
  cue(5, 'dialogue', '그러면 차를 한 잔 끓일게', '두리'),
  cue(6, 'dialogue', '꿀도 한 숟갈 넣어 줘', '하나'),
  cue(7, 'dialogue', '꿀은 어제 다 먹었는데', '두리'),
  cue(8, 'sound', '(주전자 끓는 소리)'),
  cue(9, 'lyric', '바람이 부는 저녁에', '하나'),
  cue(10, 'lyric', '따뜻한 차를 마시고', '하나'),
  cue(11, 'lyric', '너와 나란히 앉아서', '하나'),
  cue(12, 'dialogue', '이제 창문을 닫자', '두리'),
]

export const position = (cue_id: number, more: Partial<PositionUpdate> = {}): PositionUpdate => ({
  type: 'position.update',
  cue_id,
  confidence: 0.9,
  latency_ms: 0,
  ...more,
})

export const alert = (deviation_type: DeviationType, since: number, return_cue_id: number | null = null, soft?: boolean): DeviationAlert => ({
  type: 'deviation.alert',
  deviation_type,
  since,
  return_cue_id,
  ...(soft === undefined ? {} : { soft }),
})

/** 연결된 엔진의 빈 상태에서 바꿀 것만 */
export const engineState = (more: Partial<EngineState> = {}): EngineState => ({
  connection: 'open',
  opens: 1,
  position: null,
  passedIds: [],
  deviation: null,
  deviationAt: null,
  deviationLog: [],
  recognitionLog: [],
  input: null,
  onAir: null,
  lastMessageAt: null,
  error: null,
  ...more,
})

/** 이 대본으로 시작 화면을 채워 둔다 (마지막으로 시작한 설정). 소리 입력은 서버 마이크라 브라우저 마이크를 안 씀 */
export function rememberShow() {
  const csv = ['id,order,type,speaker,text', ...CUES.map((c) => [c.id, c.order, c.type, c.speaker, c.text].join(','))].join('\n')
  localStorage.setItem('helper.start', JSON.stringify({ name: '시험 공연', cueFile: 'test.csv', csv, input: 'mic' }))
}
