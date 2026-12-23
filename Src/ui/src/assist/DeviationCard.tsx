// ② 이탈 알림 카드. 대본 이탈 유형·경과 시간을 보여 주고, 대본으로 돌아오면 복귀 큐 번호를 크게 띄운다.

import type { Cue } from '../cues'
import type { DeviationAlert, DeviationType } from '../protocol'
import { RETURN_HIGHLIGHT_MS } from '../settings'
import { DEVIATION_LABEL, isOffline } from './labels'

const HEADLINE: Record<DeviationType, { during: string; returned: string }> = {
  adlib: { during: '대본에 없는 말', returned: '대본에 없는 말 → 대본으로 돌아옴' },
  skip: { during: '대사를 건너뜀', returned: '대사를 건너뜀 → 뒤 대사로 이동' },
  repeat: { during: '앞 대사를 반복', returned: '앞 대사를 반복 → 앞 대사로 돌아감' },
}

/** 이탈 알림이 없을 때 카드에 보여 줄 상태. 위에서부터 우선순위가 높다. */
export type HoldReason = 'disconnected' | 'rejoining' | 'taken' | 'stopped' | 'stale' | 'no-input' | 'song' | null

const HOLD_TEXT: Record<Exclude<HoldReason, null>, { title: string; body: string }> = {
  disconnected: {
    title: '엔진 연결 끊김',
    body: '와이파이를 확인하세요. 끊긴 동안 이 화면에서 누른 송출은 나가지 않습니다. 기존 방식대로 송출하세요. 다시 연결되면 마지막 줄부터 이어서 따라갑니다.',
  },
  rejoining: {
    title: '회차를 다시 잇는 중',
    body: '엔진에는 다시 연결됐고, 하던 회차를 이어 여는 중입니다 (길면 1분쯤). 그동안 이 화면에서 누른 송출은 나가지 않습니다. 기존 방식대로 송출하세요.',
  },
  taken: {
    title: '다른 창이 이어 받음',
    body: '이 창은 더 따라가지 않고, 여기서 누른 송출도 나가지 않습니다. 이어 받은 창에서 계속하세요.',
  },
  stale: { title: '엔진 응답 없음', body: '위치 정보가 들어오지 않습니다. 기존 방식대로 송출하세요.' },
  stopped: { title: '음성인식 멈춤', body: '위 안내를 확인하세요. 이 회차에서는 알림과 위치 추적이 더 나오지 않습니다.' },
  'no-input': { title: '음향 입력 없음', body: '소리가 들어오지 않아 알림을 멈췄습니다.' },
  song: { title: '노래 구간', body: '가사를 따라가지만, 노래 중에는 이탈 알림을 띄우지 않습니다.' },
}

interface Props {
  deviation: DeviationAlert | null
  /** deviation을 받은 시각 */
  deviationAt: number | null
  /** 화면 시계로 본 이탈 시작 시각 */
  startedAt: number
  hold: HoldReason
  cueById: Map<number, Cue>
  now: number
  /** 이탈 중 참고: 마지막으로 맞은 줄 다음의 대사 · 가사 (애드리브 뒤 보통 여기로 돌아옴) */
  nextCue?: Cue
  /** 잘못된 알림으로 닫기 (단축키 X) */
  onDismiss?: () => void
}

const seconds = (ms: number) => `${Math.max(0, Math.floor(ms / 1000))}초`

export function DeviationCard({ deviation, deviationAt, startedAt, hold, cueById, now, nextCue, onDismiss }: Props) {
  // 연결이 끊겼거나 응답이 없으면 지난 알림보다 그 사실을 먼저 알린다
  if (hold && (isOffline(hold) || hold === 'stopped')) return <HoldCard reason={hold} />

  // 약한 알림: 대본과 다른 말이 잠깐 들림 · 지금 대사를 말할 시간보다 한참 오래 말이 이어짐 · 노래 중 다른 말. 애드리브로 의심만 함.
  // 빨간 알림 대신 '확인 필요'. 이어지면 엔진이 같은 since 로 이탈 알림을 보내 빨간 카드로 바뀜
  if (deviation && deviation.return_cue_id === null && deviation.soft) {
    return (
      <section className="card card-check" aria-live="polite">
        <p className="card-meta">확인 필요 · 경과 {seconds(now - startedAt)}</p>
        <h2 className="card-title">대본에 없는 말 같음</h2>
        <p className="card-body">대본과 다른 말이 들리거나, 대사가 길게 이어지거나, 노래 중에 가사와 다른 말이 들립니다. 애드리브인지 확인하세요. 이어지면 이탈 알림으로 바뀝니다.</p>
        <NextLine cue={nextCue} />
        <DismissButton onDismiss={onDismiss} />
      </section>
    )
  }

  if (deviation && deviation.return_cue_id === null) {
    return (
      <section className="card card-during" aria-live="assertive">
        <p className="card-meta">
          대본 이탈 알림 · {DEVIATION_LABEL[deviation.deviation_type]} · 경과 {seconds(now - startedAt)}
        </p>
        <h2 className="card-title">{HEADLINE[deviation.deviation_type].during}</h2>
        <NextLine cue={nextCue} />
        <DismissButton onDismiss={onDismiss} />
      </section>
    )
  }

  const returnedAt = deviationAt ?? now
  if (deviation && deviation.return_cue_id !== null && now - returnedAt < RETURN_HIGHLIGHT_MS) {
    const cue = cueById.get(deviation.return_cue_id)
    return (
      <section className="card card-returned" aria-live="assertive">
        <p className="card-meta">
          {deviation.soft ? '확인 필요 알림' : '대본 이탈 알림'} · {DEVIATION_LABEL[deviation.deviation_type]} · 이탈{' '}
          {seconds(returnedAt - startedAt)}
        </p>
        <h2 className="card-title">{HEADLINE[deviation.deviation_type].returned}</h2>
        <p className="card-cue">#{deviation.return_cue_id}</p>
        {cue && <p className="card-cue-text">{cue.text}</p>}
        <p className="card-body">아래 송출 칸에서 확인하고 송출하세요</p>
      </section>
    )
  }

  const recent =
    deviation && deviation.return_cue_id !== null
      ? `최근: ${DEVIATION_LABEL[deviation.deviation_type]} 뒤 #${deviation.return_cue_id}로 복귀 (${seconds(now - returnedAt)} 전)`
      : null

  if (hold) return <HoldCard reason={hold} recent={recent} />

  return (
    <section className="card card-idle">
      <p className="card-meta">대본 이탈 알림</p>
      <h2 className="card-title">대본대로 진행 중</h2>
      {recent && <p className="card-recent">{recent}</p>}
    </section>
  )
}

/** 이탈 중: 돌아오면 보통 나올 다음 줄을 미리 보여 줘서 송출을 준비하게 한다 (복귀 큐가 오면 그 줄이 정답) */
function NextLine({ cue }: { cue?: Cue }) {
  if (!cue) return null
  return (
    <div className="card-next">
      <p className="card-next-label">돌아오면 보통 다음 줄 · #{cue.id}</p>
      <p className="card-cue-text">{cue.text}</p>
    </div>
  )
}

/** 배우가 대본대로 하고 있는데 알림이 떴으면 닫는다 (자동 송출도 다시 이어짐). 엔진은 이탈 판단을 다시 시작하고 기록에 남김 */
function DismissButton({ onDismiss }: { onDismiss?: () => void }) {
  if (!onDismiss) return null
  return (
    <button className="card-dismiss" onClick={onDismiss} title="배우가 대본대로 하고 있으면 닫기 (단축키 X)">
      잘못된 알림이면 닫기 <kbd>X</kbd>
    </button>
  )
}

function HoldCard({ reason, recent }: { reason: Exclude<HoldReason, null>; recent?: string | null }) {
  const text = HOLD_TEXT[reason]
  const tone = isOffline(reason) ? 'card-error' : 'card-hold'
  return (
    <section className={`card ${tone}`} aria-live="polite">
      <p className="card-meta">대본 이탈 알림 · 알림 보류</p>
      <h2 className="card-title">{text.title}</h2>
      <p className="card-body">{text.body}</p>
      {recent && <p className="card-recent">{recent}</p>}
    </section>
  )
}
