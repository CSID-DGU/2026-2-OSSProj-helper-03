// 송출이 관객에게 실제로 나갔는지. 엔진이 송출마다 답(send.ack)을 보내면 그것으로 정하고, 답이 오기 전에는 '송출됨'으로 굳히지 않는다.
// 와이파이에서 패킷만 사라지면 화면은 보냈다고 여기는데 관객에게는 안 나갔음 (QA 12/23).
// 답할 줄 모르는 엔진(12/23 이전 배포)에는 번호를 안 붙이고, 예전처럼 보내자마자 나간 것으로 본다

import type { SendAck } from './protocol'

/** sending = 답을 기다림, unsure = 2초가 지나도 답이 없거나 답을 받기 전에 끊김 (나갔는지 모름), failed = 엔진이 안 내보냄 */
export type DeliveryStatus = 'sending' | 'unsure' | 'sent' | 'failed'

export interface Delivery {
  status: DeliveryStatus
  why?: SendAck['why']
}

const SENT: Delivery = { status: 'sent' }

/** n번 송출이 어떻게 됐는지. 기록이 없으면(연습 화면) 나간 것으로 본다 */
export const deliveryOf = (engine: { sends?: Record<number, Delivery> }, n: number): Delivery => engine.sends?.[n] ?? SENT

/** 나갔거나 나가는 중인지 (아니면 다시 보낼 수 있게 한다) */
export const isOut = (d: Delivery | undefined): boolean => d?.status === 'sent' || d?.status === 'sending'

/** 팀 화면 대본 목록 · 송출 칸의 표시 */
export const DELIVERY_TAG: Record<DeliveryStatus, string> = {
  sending: '보내는 중',
  unsure: '안 나갔을 수 있음',
  sent: '송출됨',
  failed: '안 나감',
}

const WHY: Record<NonNullable<SendAck['why']>, string> = {
  late: '늦게 닿음',
  'no-session': '이 창이 연 회차가 없음',
  'no-cue': '엔진이 모르는 줄',
  empty: '빈 글자',
  channel: '송출 프로그램에 신호를 못 보냄',
}

/** 안 나간 까닭 (모르는 까닭이면 null) */
export const whyText = (d: Delivery): string | null => (d.why && WHY[d.why]) ?? null
