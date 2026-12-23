// 오퍼레이터 팝업 화면 (12/3 사회혁신가 피드백으로 새로 만듦).
// 오퍼레이터는 오롯플래닛 송출 프로그램을 그대로 쓰고, 이 화면은 그 옆에 작은 창으로 띄워 애드리브만 돕는다.
// 꼭 봐야 하는 것만: 지금 대사 · 다음 대사(애드리브가 어디 붙는지 확인용), 애드리브 카드, 음성인식 멈춤.
// 지금 · 다음 줄에는 큐 번호를 붙인다 (송출 프로그램의 자막 번호 = 우리 큐 번호). 애드리브 뒤 대본으로 돌아오거나
// 대사를 건너뛰거나 앞 대사를 반복하면, 지금 줄을 RETURN_HIGHLIGHT_MS 동안 '복귀 · 건너뜀 · 반복'으로 강조해서
// 송출 프로그램에서 몇 번으로 가야 하는지 바로 보이게 한다 (12/8. 예전에는 번호가 없고 누락 · 반복은 아무 표시가 없었음).
// 강조는 높이를 바꾸지 않는다 (아래 애드리브 후보를 누르는 중에 자리가 밀리지 않게).
// 밝고 단순하게: 깜빡임 · 지연 숫자 · 기록 목록 같은 개발용 정보는 빼고 '팀 화면'에만 둔다.

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { AutoHold } from '../assist/SendPanel'
import { AudienceQrButton } from '../AudienceQr'
import type { Cue } from '../cues'
import { deliveryOf, isOut, whyText } from '../delivery'
import { EndButton } from '../EndButton'
import type { InputChoice } from '../inputs'
import type { DeviationType, SubtitleSource } from '../protocol'
import { RETURN_HIGHLIGHT_MS, STALE_MS } from '../settings'
import { TestInput } from '../assist/TestInput'
import { formatElapsed } from '../time'
import { heardLine, isStopped, type EngineState } from '../useEngine'
import { useNow } from '../useNow'
import { AdlibCard } from './AdlibCard'
import { AdlibLines } from './AdlibLines'
import { saveAdlibLog } from './adlibLog'
import { MemoField } from './MemoField'
import './popup.css'

interface Props {
  showName: string
  cues: Cue[]
  input: InputChoice
  startedAt: number
  engine: EngineState
  /** 음성인식 중인지 (멈춤 버튼) */
  listening: boolean
  onListen: (on: boolean) => void
  /** upTo = 인식된 말을 이 받은 시각의 인식까지만 보냈음 (애드리브 후보 하나만 보낸 때). 송출 번호를 돌려주고, 연결이 끊겨 못 보냈으면 null */
  onSendSubtitle: (text: string, source: SubtitleSource, upTo?: number) => number | null
  /** 안 나갔을 수 있는 자막을 다시 보내기 (송출 번호) */
  onResend?: (n: number) => void
  onSay: (text: string) => void
  onEnd: () => void
  /** 팀용 전체 화면(예전 보조 화면)으로 */
  onTeamView: () => void
  /** 자막 넘기기 자동이 켜져 있는지 (팀 화면과 같은 상태). 자동 송출은 팀 화면이 맡고, 여기서도 켜고 끈다 (12/10) */
  autoSend: boolean
  /** 자동인데 지금 보내지 않고 기다리는 까닭 (없으면 null) */
  autoHold: AutoHold | null
  onAuto: (on: boolean) => void
  /** 팀 화면에서 인식된 애드리브를 송출한 때의 마지막 인식 시각 (두 번 송출 막기) */
  adlibConsumedAt: number
  /** 이 화면이 따로 띄운 작은 창에 있는지 (원래 창에는 팀 화면) */
  poppedOut: boolean
  /** 따로 띄우려 했는데 브라우저가 팝업을 막음 */
  popoutBlocked: boolean
  /** 이 화면을 작은 창으로 따로 띄우고 원래 창에는 팀 화면을 (두 화면 같이 보기) */
  onPopout: () => void
  /** 따로 띄운 창 닫기 */
  onPopin: () => void
  /** 1분 연습 (PracticeScreen): 단계, 맨 위 안내, '지우기'를 눌렀을 때. 단계가 바뀌면 애드리브 카드를 새로 시작하고,
   *  보낸 애드리브를 기록에 남기지 않고, 실제 회차 버튼은 숨긴다 */
  practice?: { step: string; coach: ReactNode; onClear: () => void }
}

interface SentAdlib {
  /** 송출 번호 (나갔는지는 delivery.ts 로 봄) */
  n: number
  at: number
  adlib: string
  /** 함께 보낸 원래 대사 (없으면 애드리브만) */
  anchorId: number | null
  /** 오퍼레이터 메모 (예: 관객이 웃음) */
  memo: string
}

const spoken = (c: Cue) => c.type === 'dialogue' || c.type === 'lyric'

/** 대본으로 돌아온 이탈 유형별 지금 줄 표시 */
const RETURN_TAG: Record<DeviationType, { tag: string; title: string }> = {
  adlib: { tag: '복귀', title: '애드리브 뒤 대본으로 돌아옴' },
  skip: { tag: '건너뜀', title: '대사를 건너뛰고 이 줄로 옴' },
  repeat: { tag: '반복', title: '앞 대사로 돌아가 다시 함' },
}

export function PopupScreen(props: Props) {
  const { showName, cues, input: inputMode, startedAt, engine, listening, onListen, onSendSubtitle, onSay, onEnd, onTeamView } =
    props
  const { autoSend, autoHold, onAuto, adlibConsumedAt, poppedOut, popoutBlocked, onPopout, onPopin, practice } = props
  const now = useNow()
  const { position, deviation, deviationAt, deviationLog, recognitionLog, connection, lastMessageAt, error } = engine
  const cueById = useMemo(() => new Map(cues.map((c) => [c.id, c])), [cues])
  const [sent, setSent] = useState<SentAdlib[]>([])
  const [dismissedErrorAt, setDismissedErrorAt] = useState<number | null>(null)

  // 애드리브 카드는 애드리브 알림(약한 알림 포함)에만 뜬다. 누락 · 반복은 오퍼레이터가 기존 송출 화면에서 처리
  const adlibAlert = deviation?.deviation_type === 'adlib' ? deviation : null

  const current = position ? cueById.get(position.cue_id) : undefined
  /** 엔진이 앞당겨 띄운 줄인지: 배우가 곧 말할 것으로 본 줄이고 아직 들리지 않았다 */
  const ahead = position !== null && heardLine(position).ahead
  /** 앞당긴 줄이 떠 있으면 '지금 줄'이 그 줄로 읽히므로, 보낼 줄(들은 줄)을 번호로 적는다 (QA 12/24) */
  const nowLine = ahead ? `#${heardLine(position).cueId}` : '지금 줄'
  // 방금 대본으로 돌아옴 (약한 알림은 빼고, 지금 줄이 돌아온 줄일 때만)
  const returned =
    deviation !== null &&
    deviation.return_cue_id !== null &&
    !deviation.soft &&
    deviation.return_cue_id === current?.id &&
    deviationAt !== null &&
    now - deviationAt < RETURN_HIGHLIGHT_MS
      ? RETURN_TAG[deviation.deviation_type]
      : null
  const next = useMemo(() => {
    const at = current ? cues.indexOf(current) : -1
    return at < 0 ? undefined : cues.slice(at + 1).find(spoken)
  }, [cues, current])

  const send = (subtitle: string, source: SubtitleSource, adlib: string, anchorId: number | null, upTo?: number) => {
    // 못 보냈으면 '방금 보낸 자막' · 기록에 넣지 않는다 (애드리브 카드가 쓴 글을 그대로 두고 알림)
    const n = onSendSubtitle(subtitle, source, upTo)
    if (n === null) return false
    setSent((list) => [...list, { n, at: Date.now(), adlib, anchorId, memo: '' }])
    return true
  }
  const save = (s: SentAdlib) => {
    if (!practice) saveAdlibLog(showName, s.at, s.adlib, s.anchorId !== null ? cueById.get(s.anchorId)?.text : undefined, s.memo)
  }
  // 이 브라우저의 기록에는 관객에게 나간 것이 확인된 애드리브만 남긴다 (메모를 썼으면 그때 남김)
  const saved = useRef(new Set<number>())
  useEffect(() => {
    for (const s of sent) {
      if (saved.current.has(s.at) || deliveryOf(engine, s.n).status !== 'sent') continue
      saved.current.add(s.at)
      save(s)
    }
  })
  const setMemo = (at: number, memo: string) => {
    const item = sent.find((s) => s.at === at)
    if (!item) return
    setSent((list) => list.map((s) => (s.at === at ? { ...s, memo } : s)))
    save({ ...item, memo })
  }
  const lastSent = sent[sent.length - 1]
  const lastDelivery = lastSent && deliveryOf(engine, lastSent.n)
  // 지금 대사 아래에 그 대사 뒤에 보낸 애드리브를 파란색으로 함께 보여 준다 (원래 대본에 함께 띄우기)
  const adlibsHere = current ? sent.filter((s) => s.anchorId === current.id && isOut(deliveryOf(engine, s.n))).slice(-2) : []

  const stopped = isStopped(engine)
  /** 지금 듣고 있는지. 멈춘 뒤에도 초록 점이 켜져 있어 듣는 것처럼 보였음 (12/24) */
  const hearing = listening && !stopped
  const stale = connection === 'open' && !stopped && lastMessageAt !== null && now - lastMessageAt > STALE_MS
  const shownError = error && error.at !== dismissedErrorAt ? error : null

  const head = (
    <header className="pp-head">
      <div className="pp-title">
        <h1>{showName}</h1>
        <span className="pp-muted">{formatElapsed(now - startedAt)}</span>
      </div>
      <button
        className={`pp-listen ${hearing ? 'on' : 'off'}`}
        onClick={() => onListen(!listening)}
        disabled={stopped}
        aria-pressed={!hearing}
        title={stopped ? '이 회차에서는 다시 켤 수 없습니다. 아래 안내를 보세요' : listening ? '음성인식을 멈춥니다 (요금이 나가지 않음)' : '음성인식을 다시 켭니다'}
      >
        <span className="pp-dot" aria-hidden />
        {stopped ? '음성인식 멈춤' : listening ? '음성인식 멈추기' : '음성인식 다시 켜기'}
      </button>
    </header>
  )

  return (
    <div className="pp">
      {practice ? (
        <div className="pp-practice-top">
          {practice.coach}
          {head}
        </div>
      ) : (
        head
      )}

      <div className={`pp-mode${autoSend ? ' auto' : ''}`} role="group" aria-label="자막 넘기기">
        <span className="pp-mode-label">자막 넘기기</span>
        <span className="pp-seg">
          <button aria-pressed={!autoSend} onClick={() => onAuto(false)} title="자막을 자동으로 넘기지 않습니다">
            수동
          </button>
          <button aria-pressed={autoSend} onClick={() => onAuto(true)} title="말하는 줄을 따라 자막을 바로 내보냅니다 (이탈 중 · 위치 불확실 · 큰 이동이면 멈춤)">
            자동
          </button>
        </span>
        {autoSend &&
          (autoHold?.resume ? (
            // 공연 중간에 자동을 켰거나 인터넷이 끊긴 사이 여러 줄이 지나간 때. 예전에는 팝업에 손 송출이 없어서 계속 멈춰 있었음 (12/16)
            <button
              className="pp-resume"
              onClick={autoHold.resume}
              title={
                autoHold.unsure
                  ? `지금 줄을 보냈는데 엔진의 답이 없어요. 관객 화면에 안 떴으면 누르세요${stopped ? '' : '. 다음 줄부터는 자동으로 이어 갑니다'}`
                  : stopped
                    ? '음성인식이 멈춰서 저절로 넘어가지 않아요. 누르면 지금 줄이 한 번 나갑니다'
                    : '마지막으로 보낸 줄에서 멀어서 멈췄어요. 위치가 맞으면 누르세요. 지금 줄을 보내고 자동으로 이어 갑니다'
              }
            >
              {autoHold.unsure ? '안 나갔을 수 있어요 · 다시 보내기' : stopped ? `${nowLine} 보내기` : `${nowLine}부터 이어가기`}
            </button>
          ) : (
            <span className={`pp-mode-note${autoHold ? ' hold' : ''}`}>
              {autoHold ? `멈춤 · ${autoHold.why}` : '말하는 줄을 따라 나가요'}
            </span>
          ))}
      </div>
      {popoutBlocked && !poppedOut && (
        <p className="pp-banner warn">팝업이 막혀 있어요. 주소창 오른쪽에서 팝업을 허용한 뒤 다시 눌러 주세요</p>
      )}
      {connection === 'taken' ? (
        <p className="pp-banner error">
          다른 창에서 이 회차를 이어 받았어요. 이 창은 더 따라가지 않아요
          <button className="pp-link" onClick={onEnd}>
            처음으로
          </button>
        </p>
      ) : connection === 'rejoining' ? (
        // 엔진에는 다시 붙었는데 엔진이 끊기기 전 연결의 회차를 아직 닫지 않았을 때 (App 이 3초마다 다시 시도)
        <p className="pp-banner warn">회차를 다시 잇는 중이에요 (길면 1분쯤). 그동안 자막 송출은 멈춰 있어요</p>
      ) : (
        connection !== 'open' && (
          <p className="pp-banner warn">
            엔진과 연결이 끊겼어요. 자막 송출도 멈췄어요. 와이파이를 확인해 주세요
            {!stopped && '. 다시 연결되면 마지막 줄부터 이어서 따라가요'}
          </p>
        )
      )}
      {stale && listening && (
        <p className="pp-banner warn">
          엔진 응답이 늦어요. 와이파이가 느릴 수 있어요
          {lastDelivery && !isOut(lastDelivery) && '. 이 안내가 사라지면 다시 보내기를 눌러 주세요'}
        </p>
      )}
      {shownError && (
        <p className="pp-banner error">
          {shownError.message}
          <button className="pp-link" onClick={() => (shownError.during === 'recognize' ? setDismissedErrorAt(shownError.at) : onEnd())}>
            {shownError.during === 'recognize' ? '닫기' : '처음으로'}
          </button>
        </p>
      )}

      <section
        className={`pp-card pp-script${returned ? ` returned ${deviation?.deviation_type}` : ''}`}
        aria-label="지금 대사"
        aria-live="polite"
      >
        <div
          className="pp-row"
          title={returned ? `${returned.title}. 송출 프로그램에서 #${current?.id} 으로` : ahead ? '곧 말할 것으로 보고 먼저 띄운 줄이에요. 아직 들리지 않았어요' : undefined}
        >
          <span className={`pp-tag${returned ? ' pp-tag-returned' : ahead ? ' pp-tag-ahead' : ''}`}>{returned ? returned.tag : ahead ? '예상' : '지금'}</span>
          <div>
            <p className="pp-now">{current ? <Line cue={current} /> : <span className="pp-muted">대사를 기다리는 중</span>}</p>
            {adlibsHere.map((s) => (
              <p key={s.at} className="pp-adlib-line">
                {s.adlib}
              </p>
            ))}
          </div>
        </div>
        <div className="pp-row">
          <span className="pp-tag pp-tag-next">다음</span>
          <p className="pp-next">{next ? <Line cue={next} /> : <span className="pp-muted">-</span>}</p>
        </div>
      </section>

      <AdlibCard
        key={practice?.step}
        deviation={adlibAlert}
        deviationLog={deviationLog}
        recognitionLog={listening ? recognitionLog : []}
        now={now}
        anchorCueId={engine.sureCueId === undefined ? (position ? heardLine(position).cueId : null) : engine.sureCueId}
        cueById={cueById}
        onSend={send}
        consumedFloor={adlibConsumedAt}
        onClear={practice?.onClear}
      />

      {lastSent && (
        <section className="pp-card pp-last" aria-label="마지막으로 보낸 애드리브">
          {isOut(lastDelivery) ? (
            <span className={`pp-preview-label${lastDelivery.status === 'sending' ? ' pp-late' : ''}`}>
              {lastDelivery.status === 'sending' ? '보내는 중이에요' : '방금 보낸 자막'}
            </span>
          ) : (
            <p className="pp-unsent pp-unsure" role="alert">
              <span>
                {lastDelivery.status === 'unsure'
                  ? '엔진의 답이 없어 안 나갔을 수 있어요'
                  : `송출되지 않았어요${whyText(lastDelivery) ? ` (${whyText(lastDelivery)})` : ''}`}
              </span>
              <button className="pp-ghost" disabled={connection !== 'open'} onClick={() => props.onResend?.(lastSent.n)}>
                다시 보내기
              </button>
            </p>
          )}
          <p>
            <AdlibLines anchor={lastSent.anchorId !== null ? cueById.get(lastSent.anchorId) : undefined} adlib={lastSent.adlib} />
          </p>
          <MemoField key={lastSent.at} initial={lastSent.memo} onSave={(memo) => setMemo(lastSent.at, memo)} />
        </section>
      )}

      {inputMode === 'text' && (
        <details className="pp-test">
          <summary>시험용 대사 입력</summary>
          <TestInput cues={cues} currentId={position ? heardLine(position).cueId : null} onSay={onSay} />
        </details>
      )}

      {!practice && (
        <footer className="pp-foot">
          <AudienceQrButton className="pp-link" />
          {poppedOut ? (
            <button className="pp-link" onClick={onPopin} title="이 작은 창을 닫습니다 (원래 창의 팀 화면은 그대로)">
              이 창 닫기
            </button>
          ) : (
            <>
              <button className="pp-link" onClick={onTeamView}>
                팀 화면
              </button>
              <button className="pp-link" onClick={onPopout} title="이 화면을 작은 창으로 따로 띄우고, 여기에는 팀 화면을 보여 줍니다">
                같이 보기
              </button>
            </>
          )}
          <EndButton className="pp-link danger" onEnd={onEnd} />
        </footer>
      )}
    </div>
  )
}

function Line({ cue }: { cue: Cue }) {
  return (
    <>
      <span className="pp-num">#{cue.id}</span>
      {cue.speaker && <span className="pp-speaker">{cue.speaker}</span>}
      {cue.type === 'lyric' ? `♪ ${cue.text.replace(/^♪\s*|\s*♪$/g, '')}` : cue.text}
    </>
  )
}
