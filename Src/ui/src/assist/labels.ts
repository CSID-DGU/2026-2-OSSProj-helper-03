import type { DeviationType } from '../protocol'
import type { HoldReason } from './DeviationCard'

export const DEVIATION_LABEL: Record<DeviationType, string> = {
  skip: '누락',
  repeat: '반복',
  adlib: '애드리브',
}

/** 엔진이 보내는 위치 · 알림을 믿을 수 없는 상태인지 (송출도 안 나감) */
export const isOffline = (hold: HoldReason): boolean =>
  hold === 'disconnected' || hold === 'rejoining' || hold === 'taken' || hold === 'stale'
