// ② 보조 화면 (공연 중, 보기 전용). 기준: 수행계획서 그림 4 보조 화면 와이어프레임.
// 송출은 기본(수동)으로 엔진이 추천한 큐 · 애드리브 임시 자막을 오퍼레이터가 확인하고 직접 한다 (요구사항 R3).
// 상단 '자막 넘기기'를 자동으로 켜면 추천 큐가 앞으로 바뀔 때 바로 보낸다. 이탈 중, 위치 불확실, 엔진 연결 문제,
// 마지막 송출 줄에서 AUTO_SEND_MAX_STEP 줄 넘게 가는 큰 이동이면 보내지 않고 오퍼레이터를 기다린다. 회차마다 수동으로 시작.
// 위치 맞추기(대본 줄 클릭 · 이전/다음)는 송출이 아니라 엔진의 추정 위치만 고친다.

import { useEffect, useMemo, useRef, useState } from 'react'
import type { Cue } from '../cues'
import { canRetry, deliveryOf, isOut, whyText } from '../delivery'
import { songBlock } from '../subtitleText'
import { INPUT_LABEL, type InputChoice } from '../inputs'
import type { SubtitleSource } from '../protocol'
import { AUTO_SEND_MAX_STEP, AUTO_SEND_TRIES, NEXT_LINES_SHOWN, PASSED_MAX_SHOWN, RETURN_HIGHLIGHT_MS, STALE_MS } from '../settings'
import { shortcutEvent } from '../shortcuts'
import { heardLine, isStopped, startedAt as deviationStart, type EngineState } from '../useEngine'
import { useBrightness } from '../useBrightness'
import { useNow } from '../useNow'
import { shortFollowers } from '../shortLines'
import { formatElapsed } from '../time'
import { AdlibPanel, type SentSubtitle } from './AdlibPanel'
import { AudioPlayer } from './AudioPlayer'
import { BrightnessSlider, DimLayer } from './Brightness'
import { AudienceQrButton } from '../AudienceQr'
import { EndButton } from '../EndButton'
import { DeviationCard, type HoldReason } from './DeviationCard'
import { isOffline } from './labels'
import { DeviationTimeline } from './DeviationTimeline'
import { EdgeFlash } from './EdgeFlash'
import { PhonePreview } from './PhonePreview'
import { RecognitionLog } from './RecognitionLog'
import { type AutoHold, SendPanel, type SendMode } from './SendPanel'
import { ScriptList } from './ScriptList'
import { TestInput } from './TestInput'
import './assist.css'

const ERROR_HEADLINE = {
  'session.start': '회차를 시작하지 못했습니다',
  recognize: '음성인식 오류',
  limit: '사용 시간이 끝났습니다',
} as const

interface Props {
  showName: string
  cues: Cue[]
  input: InputChoice
  /** 회차 시작 시각 (epoch ms) */
  startedAt: number
  engine: EngineState
  threshold: number
  onEnd: () => void
  /** 대사 입력 모드에서 입력한 대사를 보냄 */
  onSay: (text: string) => void
  /** 애드리브 임시 자막 송출. 아래 송출 셋은 송출 번호를 돌려주고, 연결이 끊겨 못 보냈으면 null (보낸 것으로 표시하지 않고 알림) */
  onSendSubtitle: (text: string, source: SubtitleSource) => number | null
  /** 안 나갔을 수 있는 임시 자막을 다시 보내기 */
  onResend: (n: number) => void
  /** 위치 맞추기: 추정 위치를 이 큐로 */
  onJump: (cueId: number) => void
  /** 대본 큐 송출 (오퍼레이터가 확인하고 누름). 관객 화면은 신호 하나에 한 줄이라 한 번에 한 줄 */
  onSendCue: (cueId: number, auto: boolean) => number | null
  /** 관객 화면 비우기 (blackout 신호) */
  onClearScreen: () => number | null
  /** 이탈 알림을 잘못된 알림으로 닫음 (since = 그 알림의 since) */
  onDismissDeviation: (since: number) => void
  /** 오퍼레이터 팝업 화면으로 돌아가기 (이 화면은 팀 시험 · 발표용) */
  onSimpleView?: () => void
  /** 자막 넘기기 수동 / 자동. App 이 들고 있어서 팝업 화면에 다녀와도 그대로 (예전에는 이 화면이 다시 그려지면 수동으로 돌아감) */
  mode: SendMode
  onMode: (mode: SendMode) => void
  /** 자동인데 지금 보내지 않고 기다리는 까닭을 알림 (팝업 화면에도 보여 주려고) */
  onAutoHold?: (hold: AutoHold | null) => void
  /** 팝업 화면을 작은 창으로 따로 띄웠는지 / 띄우기 · 닫기 (두 화면 같이 보기) */
  poppedOut?: boolean
  popoutBlocked?: boolean
  onPopout?: () => void
  onPopin?: () => void
  /** 이번 회차에 보낸 임시 자막 (팝업에서 보낸 애드리브 포함) */
  sent: SentSubtitle[]
  /** 음성인식 중인지 / 멈춤 · 다시 켜기 (팝업 화면과 같은 상태) */
  listening: boolean
  onListen: (on: boolean) => void
  /** 팝업에서 인식된 애드리브를 송출한 때의 마지막 인식 시각 (후보 하나만 보냈으면 그 후보가 끝나는 인식). 그 전 인식은 애드리브 칸에서 뺌 (두 번 송출 막기) */
  adlibConsumedAt: number
  /** 지금 보이는 화면인지. 팝업 화면을 보는 동안에는 숨겨 두고(자동 넘기기는 계속), 녹음 같이 듣기는 끈다 */
  active: boolean
}

export function AssistScreen(props: Props) {
  const { showName, cues, input: inputMode, startedAt, engine, threshold, onEnd, onSay, onSendSubtitle, onJump, onSendCue, onClearScreen, onDismissDeviation } =
    props
  const { mode, onMode, sent, listening, onListen, adlibConsumedAt, active } = props
  const now = useNow()
  const brightness = useBrightness()
  /** 이번 회차에 송출한 대본 큐 전부 (오래된 것부터). n = 송출 번호, id = 보낸 큐 (가사면 묶음 첫 줄), ids = 함께 나간 줄, at = 누른 시각 */
  const [cueSends, setCueSends] = useState<{ n: number; id: number; ids: number[]; at: number }[]>([])
  /** 관객 화면을 비운 송출 번호들 */
  const [clears, setClears] = useState<number[]>([])
  /** 닫은 엔진 오류 (받은 시각). 같은 오류는 다시 띄우지 않는다 */
  const [dismissedErrorAt, setDismissedErrorAt] = useState<number | null>(null)
  /** 마지막으로 누른 송출 (n = null 이면 연결이 끊겨 보내지 못함). 안 나갔으면 위에 알린다. 끊긴 동안 누른 것은 나중에 몰아서 보내지 않는다 */
  const [tried, setTried] = useState<{ n: number | null; what: string; again: Cue | 'clear' | 'subtitle' } | null>(null)
  const cueById = useMemo(() => new Map(cues.map((c) => [c.id, c])), [cues])
  const { position, passedIds, deviationAt, deviationLog, recognitionLog, input, connection, lastMessageAt, error, sends, airing } = engine
  /** 실제로 들은 줄. 엔진이 화면 줄을 한 줄 앞당겼으면(ahead) 화면에 띄운 position.cue_id 의 앞 줄이다 */
  const heard = position && heardLine(position)
  const heardId = heard?.cueId ?? null
  /** 큐마다 가장 최근 송출이 나갔는지 */
  const delivery = useMemo(() => new Map(cueSends.flatMap((s) => s.ids.map((id) => [id, deliveryOf({ sends }, s.n)] as const))), [cueSends, sends])
  /** 마지막으로 송출한 대본 큐 (안 나갔거나 나갔는지 모르는 것은 빼서, ↓ 가 그 줄부터 다시 보내게) */
  const sentCueId = cueSends.findLast((s) => isOut(deliveryOf({ sends }, s.n)))?.id ?? null
  // 오퍼레이터가 잘못된 알림으로 닫은 이탈 (since). 닫은 알림은 카드 · 깜빡임 · 자동 송출 멈춤에서 빼고, 복귀 알림도 숨긴다
  const [dismissed, setDismissed] = useState<number[]>([])
  const deviation = engine.deviation && dismissed.includes(engine.deviation.since) ? null : engine.deviation
  const dismissDeviation = () => {
    if (!deviation || deviation.return_cue_id !== null) return
    setDismissed((list) => [...list, deviation.since])
    onDismissDeviation(deviation.since)
  }
  const shownError = error && error.at !== dismissedErrorAt ? error : null

  const stopped = isStopped(engine)
  const stale = connection === 'open' && lastMessageAt !== null && now - lastMessageAt > STALE_MS
  const noInput = input !== null && input.audio_level === 0
  const song = input?.segment === 'song'

  const hold: HoldReason =
    connection === 'rejoining' || connection === 'taken' ? connection : connection !== 'open' ? 'disconnected' : stopped ? 'stopped' : stale ? 'stale' : noInput ? 'no-input' : song ? 'song' : null

  const deviationEntry = deviation && deviationLog.find((e) => e.since === deviation.since)
  const deviating = deviation !== null && deviation.return_cue_id === null

  // 보낸 기록은 App 이 모음
  const sendSubtitle = (text: string, source: SubtitleSource) => {
    const n = onSendSubtitle(text, source)
    setTried({ n, what: '애드리브 임시 자막', again: 'subtitle' })
    return n !== null
  }

  // 곧 나올 짧은 줄: 지금 줄 바로 뒤의 짧은 대사들 (대본 목록에 '곧 나옴' 표시)
  const followers = useMemo(() => shortFollowers(cues, position?.cue_id ?? null), [cues, position?.cue_id])

  // 방금 돌아온 줄. 10초 동안 대본 목록에 '복귀'로 표시한다. 약한 알림('확인 필요')의 복귀는 뺌: 짧은 애드리브 · 잘못된 약한 알림 뒤
  // 엔진 위치가 이미 앞 줄로 가 있는데 복귀 큐에 10초 머물러 수동 송출이 지난 줄을 보낼 수 있었음
  const returnId =
    deviation?.return_cue_id != null && !deviation.soft && deviationAt !== null && now - deviationAt < RETURN_HIGHLIGHT_MS
      ? deviation.return_cue_id
      : null
  // 추천 칸에는 그 줄이 나갈 때까지만 고정한다. 나간 뒤에도 10초를 채우면 Space 가 같은 줄만 거듭 보내고 그사이 말한 줄은 빠졌음 (QA 12/24).
  // 애드리브 전에 나간 줄로 돌아왔으면 배우가 그 줄을 말하는 동안만 고정한다: 앞당긴 줄이 먼저 칸을 차지해 아직 안 한 줄이 나가지 않게
  const returnOut =
    returnId !== null &&
    (heardId === returnId
      ? cueSends.some((s) => s.at >= (deviationAt ?? 0) && s.ids.includes(returnId) && isOut(deliveryOf({ sends }, s.n)))
      : isOut(delivery.get(returnId)))
  // 오퍼레이터가 대본 목록에서 다른 줄로 옮겼으면 (엔진이 틀린 줄로 돌아온 때) 이 복귀의 고정은 푼다. 안 그러면 옮긴 뒤에도 Space 가 틀린 줄을 보냈음.
  // 엔진이 옮긴 위치를 답하기 전까지는 누른 줄을 권한다: 답이 늦어도 틀린 줄이 나가지 않게
  const [moved, setMoved] = useState<{ since: number; to: number; before: typeof position } | null>(null)
  const movedOff = moved !== null && moved.since === deviation?.since && moved.to !== returnId ? moved : null
  const pinnedId = returnId === null || returnOut ? null : !movedOff ? returnId : movedOff.before === position ? movedOff.to : null
  const jump = (cueId: number) => {
    // 끊긴 동안 누른 것은 엔진에 가지 않으므로 옮긴 것으로 치지 않는다
    if (deviation && returnId !== null && connection === 'open') setMoved({ since: deviation.since, to: cueId, before: position })
    onJump(cueId)
  }

  // 마지막으로 송출한 줄의 자리 (가사면 묶음 첫 줄 ~ 끝 줄)
  const indexById = useMemo(() => new Map(cues.map((c, i) => [c.id, i])), [cues])
  const sentBlock = useMemo(() => (sentCueId !== null ? songBlock(cues, sentCueId) : []), [cues, sentCueId])
  const firstIndex = sentBlock.length > 0 ? (indexById.get(sentBlock[0].id) ?? -1) : -1
  const lastIndex = sentBlock.length > 0 ? (indexById.get(sentBlock[sentBlock.length - 1].id) ?? -1) : -1

  // 송출 칸: 추천 큐 (복귀 직후면 복귀 큐가 나갈 때까지 복귀 큐). 송출은 오퍼레이터가 확인하고 누른다.
  // 엔진이 다음 줄을 앞당겼어도 들은 줄을 보낼 때까지는 들은 줄을 둔다: 들은 줄이 뜨고 1초도 안 돼 앞당긴 줄이 칸을 차지해서, Space 가 들은
  // 줄을 건너뛰었음 (QA 12/24, 8줄 가운데 2줄). 마지막으로 나간 줄이 들은 줄 ~ 앞당긴 줄이면 보낸 것으로 본다. 들은 줄이 넘어가면 새 줄로 바뀐다
  const waiting =
    position !== null && heard?.ahead && !(lastIndex >= (indexById.get(heard.cueId) ?? -1) && firstIndex <= (indexById.get(position.cue_id) ?? -1))
  const suggestId = pinnedId ?? (waiting ? heardId : position?.cue_id) ?? null
  // 곧 나올 짧은 줄: 1초도 안 되는 짧은 대사는 추적이 건너뛰기 쉬워서 송출 칸에 미리 보여 주고 줄마다 따로 송출한다
  const suggestFollowers = useMemo(() => shortFollowers(cues, suggestId), [cues, suggestId])
  // 지나간 줄: 추적이 지금 줄로 오면서 화면에 안 띄운 줄 (엔진이 말한 것으로 본 줄). 송출 칸에 참고로만 보여 준다
  // (이미 말한 줄이라 관객 화면에는 보내지 않음). 복귀 큐를 추천할 때는 쓰지 않고, 이미 송출한 줄은 뺀다
  const suggestPassed = useMemo(
    () =>
      suggestId !== null && (suggestId === position?.cue_id || suggestId === heardId)
        ? passedIds
            .filter((id) => !isOut(delivery.get(id)))
            .slice(-PASSED_MAX_SHOWN)
            .flatMap((id) => cueById.get(id) ?? [])
        : [],
    [suggestId, position?.cue_id, heardId, passedIds, delivery, cueById],
  )
  // 송출: 추천 큐, 곧 나올 짧은 줄, 다음 상황 자막 모두 누른 줄 하나만 보낸다.
  // 노래 가사는 3 ~ 4줄 묶음으로: 묶음 첫 줄 번호를 보내고 관객 화면에 묶음 전체를 띄운다. 묶음 줄은 모두 송출한 것으로.
  // 못 보냈으면 '송출됨' · 미리보기 · ↓ 다음 줄을 그대로 둔다 (예전에는 끊긴 동안 ↓ 를 누르면 안 나간 줄이 송출됨으로 넘어갔음).
  // 보냈으면 엔진의 답이 올 때까지 '보내는 중'이고, 답이 없거나 안 나갔다고 하면 ↓ 다음 줄도 그 줄로 되돌아온다
  const sendCue = (cue: Cue, auto = false) => {
    const block = songBlock(cues, cue.id)
    const first = block[0] ?? cue
    const n = onSendCue(first.id, auto)
    setTried({ n, what: `#${first.id} ${first.text}`, again: cue })
    if (n === null) return
    const ids = (block.length > 0 ? block : [cue]).map((c) => c.id)
    setCueSends((list) => [...list, { n, id: first.id, ids, at: Date.now() }])
  }

  // ↓ ↑ 손 송출: 마지막으로 송출한 대본 큐의 다음 줄 / 앞 줄 (대본 목록 순서, 상황 설명 줄 포함).
  // 가사 묶음을 보냈으면 묶음 끝 다음 줄 / 묶음 앞 줄 (노래는 ↓ 한 번에 다음 묶음). 자동 넘기기도 묶음 안에서는 다시 안 보냄
  /** 나갔든 못 나갔든 마지막으로 보낸 줄. 자동 넘기기의 '큰 이동'만 여기서부터 잰다: 나간 줄부터 재면 못 나간 줄만큼 일찍 멈췄음 (QA 12/24) */
  const triedIndex = indexById.get(cueSends.at(-1)?.ids.at(-1) ?? NaN) ?? -1
  const nextLine = cues[lastIndex + 1]
  const prevLine = firstIndex > 0 ? cues[firstIndex - 1] : undefined
  // 그다음 줄들: 다음 줄(↓) 뒤로 몇 줄을 미리 보여 준다 (손 송출할 때 앞으로 올 줄을 보며 준비)
  const afterLines = cues.slice(lastIndex + 2, lastIndex + 2 + NEXT_LINES_SHOWN)

  // 이탈 중 참고: 추적기가 마지막으로 맞은 줄 다음의 대사 · 가사 (애드리브가 끝나면 보통 이 줄로 돌아옴)
  const devNextCue = useMemo(() => {
    const at = deviating && heardId !== null ? indexById.get(heardId) : undefined
    return at === undefined ? undefined : cues.slice(at + 1).find((c) => c.type === 'dialogue' || c.type === 'lyric')
  }, [deviating, heardId, indexById, cues])

  const clearScreen = () => {
    const n = onClearScreen()
    setTried({ n, what: '관객 화면 비우기', again: 'clear' })
    if (n !== null) setClears((list) => [...list, n])
  }

  // X = 이탈 알림 닫기, A = 자동 켜기/끄기 (단축키 처리는 최신 값으로)
  const latestDismiss = useRef(dismissDeviation)
  const latestMode = useRef({ mode, onMode })
  useEffect(() => {
    latestDismiss.current = dismissDeviation
    latestMode.current = { mode, onMode }
  })

  // A = 자막 넘기기 자동 켜기/끄기, Esc = 자동 끄기 (자동이 잘못 갈 때 바로 멈춤), X = 이탈 알림 닫기
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!shortcutEvent(e)) return
      const { mode: m, onMode: set } = latestMode.current
      if (e.code === 'KeyA') set(m === 'auto' ? 'manual' : 'auto')
      else if (e.code === 'Escape') set('manual')
      else if (e.code === 'KeyX') latestDismiss.current()
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // 자동: 추정 위치가 마지막 송출 줄보다 앞(AUTO_SEND_MAX_STEP 줄 안)으로 오면 보낸다. 못 보내면 까닭을 송출 칸에 보여 준다.
  // 송출 칸은 복귀 큐가 나갈 때까지 (길면 10초) 복귀 큐를 크게 보여 주지만, 그사이 추적이 앞으로 가면 자동은 추정 위치를 따라간다
  // (복귀하면 엔진 위치도 복귀 큐로 오므로 복귀 큐는 그대로 보내진다)
  // 엔진이 앞당겨 띄운 줄은 배우가 아직 말하지 않은 줄이라 자동으로 보내지 않는다. 들은 줄로 판단하므로 앞당기지 않을 때와 같은 줄이 같은 때 나간다
  const uncertain = heard !== null && heard.confidence < threshold
  // 전달이 멈춰 못 나간 줄은 같은 연결이 풀린 뒤에도 배우가 그 줄이면 다시 보낸다 (안 그러면 다음 줄까지 관객이 앞줄을 봄, QA 12/24).
  // 새로 붙었으면 다시 보내지 않는다: 그사이 배우가 앞으로 갔으면 지난 자막이 뜬다. 오퍼레이터가 누르거나 다음 줄로 가면 이어진다
  const auto = useMemo((): { cue?: Cue; hold: string | null; jump?: Cue; unsure?: boolean } => {
    if (mode !== 'auto') return { hold: null }
    if (isOffline(hold)) return { hold: '엔진 연결 확인' }
    if (deviating) return { hold: deviation?.soft ? '확인 필요' : '이탈 중' }
    const target = heardId
    const at = target === null ? undefined : indexById.get(target)
    if (target === null || at === undefined || at <= lastIndex || isOut(delivery.get(target))) return { hold: hold === 'stopped' ? '음성인식 멈춤' : null }
    const last = delivery.get(target)
    const tries = cueSends.filter((s) => s.ids.includes(target)).length
    if (last && !uncertain && tries < AUTO_SEND_TRIES && canRetry(last, lastMessageAt)) return { cue: cueById.get(target), hold: null }
    if (last) return { hold: '안 나갔을 수 있음', jump: cueById.get(target), unsure: true }
    // 멈춘 뒤 위치가 바뀌는 것은 오퍼레이터가 줄을 옮길 때뿐이다. 옮기는 것은 송출이 아니므로 저절로 보내지 않고 버튼으로만
    if (hold === 'stopped') return { hold: '음성인식 멈춤', jump: cueById.get(target) }
    if (uncertain) return { hold: '위치 불확실' }
    if (at - triedIndex > AUTO_SEND_MAX_STEP) return { hold: '큰 이동, 직접 송출', jump: cueById.get(target) }
    return { cue: cueById.get(target), hold: null }
  }, [mode, hold, deviating, deviation?.soft, heardId, indexById, lastIndex, triedIndex, delivery, uncertain, cueById, cueSends, lastMessageAt])
  const latestSend = useRef(sendCue)
  useEffect(() => {
    latestSend.current = sendCue
  })
  useEffect(() => {
    if (auto.cue) latestSend.current(auto.cue, true)
  }, [auto.cue])
  const { onAutoHold } = props
  useEffect(() => {
    const { hold: why, jump, unsure } = auto
    onAutoHold?.(why === null ? null : { why, unsure, resume: jump && (() => latestSend.current(jump)) })
  }, [auto, onAutoHold])

  // 다음 상황 자막: 추천 큐 바로 뒤의 상황 설명 줄(음향 · 암전 · 안내) 중 아직 송출하지 않은 첫 줄. 다음 대사 · 가사가 나오면 멈춘다
  const nextDesc = useMemo(() => {
    const at = cues.findIndex((c) => c.id === suggestId)
    if (at < 0) return undefined
    for (const cue of cues.slice(at + 1)) {
      if (cue.type === 'dialogue' || cue.type === 'lyric') return undefined
      if (!isOut(delivery.get(cue.id))) return cue
    }
    return undefined
  }, [cues, suggestId, delivery])

  // 휴대폰 미리보기: 가장 마지막에 나간 것이 확인된 것 (대본 큐, 애드리브 임시 자막, 화면 비우기)
  const shownTemp = sent.find((s) => s.n === airing)
  const shownCue = cueSends.find((s) => s.n === airing)
  const shownBlock = useMemo(() => (shownCue ? songBlock(cues, shownCue.id) : []), [cues, shownCue])
  const cleared = clears.some((n) => n === airing)

  const resend = () => {
    if (!tried) return
    if (tried.again === 'subtitle') {
      if (tried.n !== null) props.onResend(tried.n)
    } else if (tried.again === 'clear') clearScreen()
    else sendCue(tried.again)
  }
  const missed = tried && (tried.n === null ? 'offline' : deliveryOf(engine, tried.n))

  return (
    <div className={`assist${mode === 'auto' ? ' auto-on' : ''}`}>
      <EdgeFlash deviation={deviation} />
      <DimLayer level={brightness.level} />
      <header className="assist-head">
        <div className="title">
          <h1 className="show-name">{showName}</h1>
          <span className="elapsed" title="회차를 시작한 뒤 흐른 시간">
            {formatElapsed(now - startedAt)}
          </span>
          <span className="mode-label">{INPUT_LABEL[inputMode]}</span>
        </div>
        <div className="status">
          {inputMode === 'file' && active && <AudioPlayer session={startedAt} engineSec={input?.audio_sec ?? null} />}
          {listening && hold !== 'stopped' ? (
            <InputBadge hold={hold} level={input?.audio_level ?? null}  />
          ) : (
            <span className="badge badge-warn">음성인식 멈춤</span>
          )}
          <button
            className="ghost small"
            aria-pressed={!listening || stopped}
            disabled={stopped}
            onClick={() => onListen(!listening)}
            title={stopped ? '이 회차에서는 다시 켤 수 없습니다. 아래 안내를 보세요' : listening ? '음성인식을 멈춥니다 (팝업 화면의 버튼과 같음, 요금이 나가지 않음)' : '음성인식을 다시 켭니다'}
          >
            {listening ? '음성인식 멈추기' : '음성인식 다시 켜기'}
          </button>
          <span className={`badge ${song ? 'badge-song' : ''}`}>{song ? '노래 구간' : '대사 구간'}</span>
          {position && <span className="latency">지연 {(position.latency_ms / 1000).toFixed(1)}초</span>}
          <button
            className={`ghost small mode-toggle${mode === 'auto' ? ' mode-auto' : ''}`}
            aria-pressed={mode === 'auto'}
            onClick={() => onMode(mode === 'auto' ? 'manual' : 'auto')}
            title="자막 넘기기 (단축키 A, 끄기 Esc). 수동: 오퍼레이터가 Space(추천 큐) · ↓(다음 줄)로 송출. 자동: 추천 큐가 앞으로 바뀌면 바로 송출 (이탈 중 · 불확실 · 큰 이동이면 멈춤)"
          >
            자막 넘기기 {mode === 'auto' ? '자동' : '수동'}
          </button>
          <BrightnessSlider level={brightness.level} onChange={brightness.set} />
          <AudienceQrButton />
          {props.poppedOut ? (
            <button className="ghost small" onClick={props.onPopin} title="따로 띄운 팝업 화면 창을 닫습니다">
              팝업 창 닫기
            </button>
          ) : (
            <>
              {props.onSimpleView && (
                <button className="ghost small" onClick={props.onSimpleView}>
                  팝업 화면
                </button>
              )}
              {props.onPopout && (
                <button
                  className="ghost small"
                  onClick={props.onPopout}
                  title="팝업 화면을 작은 창으로 따로 띄워 이 화면과 같이 봅니다 (회차 · 마이크는 이 창 하나로 그대로)"
                >
                  팝업 같이 보기
                </button>
              )}
              {props.popoutBlocked && <span className="badge badge-warn">팝업이 막혀 있음 (주소창 오른쪽에서 허용)</span>}
            </>
          )}
          <EndButton className="ghost small" onEnd={onEnd} />
        </div>
        {connection === 'taken' && (
          <div className="engine-error" role="alert">
            <span>다른 창에서 이 회차를 이어 받았습니다 · 이 창은 더 따라가지 않습니다</span>
            <button className="small" onClick={onEnd}>
              시작 화면으로
            </button>
          </div>
        )}
        {missed && (missed === 'offline' || !isOut(missed)) && (
          <div className="engine-error" role="alert">
            <span>
              {missed === 'offline'
                ? '연결이 끊겨 송출되지 않았습니다'
                : missed.status === 'unsure'
                  ? '엔진의 답이 없어 안 나갔을 수 있습니다'
                  : `송출되지 않았습니다${whyText(missed) ? ` (${whyText(missed)})` : ''}`}{' '}
              · {tried.what}
            </span>
            {/* 끊겨서 못 보낸 임시 자막은 쓴 글이 애드리브 칸에 그대로 있어서 거기서 보낸다 */}
            {(missed !== 'offline' || tried.again !== 'subtitle') && (
              <button className="small" disabled={connection !== 'open'} onClick={resend}>
                다시 보내기
              </button>
            )}
            <button className="ghost small" onClick={() => setTried(null)}>
              닫기
            </button>
          </div>
        )}
        {shownError && (
          <div className="engine-error" role="alert">
            <span>
              {ERROR_HEADLINE[shownError.during]} · {shownError.message}
            </span>
            {shownError.during !== 'recognize' ? (
              <button className="small" onClick={onEnd}>
                시작 화면으로
              </button>
            ) : (
              <button className="ghost small" onClick={() => setDismissedErrorAt(shownError.at)}>
                닫기
              </button>
            )}
          </div>
        )}
      </header>

      <div className="assist-body">
        <ScriptList
          cues={cues}
          currentId={position?.cue_id ?? null}
          confidence={heard?.confidence ?? null}
          ahead={heard?.ahead}
          threshold={threshold}
          returnId={returnId}
          paused={noInput}
          followerIds={followers.map((f) => f.id)}
          delivery={delivery}
          onJump={jump}
          visible={active}
        />

        {/* 오른쪽: 위에서부터 알림 → 자막 송출 → 애드리브 임시 자막 → 휴대폰 미리보기 → 이탈 기록. 순서 고정 */}
        <div className="side">
          <DeviationCard
            deviation={deviation}
            deviationAt={deviationAt}
            startedAt={deviationEntry ? deviationStart(deviationEntry) : (deviation?.since ?? 0)}
            hold={hold}
            cueById={cueById}
            now={now}
            nextCue={devNextCue}
            onDismiss={dismissDeviation}
          />
          <SendPanel
            cue={suggestId !== null ? cueById.get(suggestId) : undefined}
            ahead={heard?.ahead && suggestId === position?.cue_id}
            followers={suggestFollowers}
            passed={suggestPassed}
            desc={nextDesc}
            delivery={delivery}
            deviating={deviating}
            next={nextLine}
            after={afterLines}
            prev={prevLine}
            mode={mode}
            autoHold={auto.hold}
            onSend={sendCue}
            blockSize={(cue) => songBlock(cues, cue.id).length}
          />
          <AdlibPanel
            deviationSince={deviating && deviation ? deviation.since : null}
            deviationLog={deviationLog}
            recognitionLog={recognitionLog}
            sent={sent}
            deliveryOf={(n) => deliveryOf(engine, n)}
            onResend={connection === 'open' ? props.onResend : undefined}
            now={now}
            consumedFloor={adlibConsumedAt}
            onSend={sendSubtitle}
          />
          <PhonePreview
            cues={shownBlock}
            temp={shownTemp?.text}
            cleared={cleared}
            onClear={clearScreen}
          />
          <DeviationTimeline log={deviationLog} now={now} dismissed={dismissed} />
        </div>
      </div>

      {/* 아래: 팀용 도구 (테스트 입력 · 성능 확인). 오퍼레이터 화면과 구분되게 얇게 */}
      <div className="team-tools">
        {inputMode === 'text' && <TestInput cues={cues} currentId={heardId} onSay={onSay} />}
        <RecognitionLog entries={recognitionLog} cueById={cueById} startedAt={startedAt} threshold={threshold} />
      </div>
    </div>
  )
}

function InputBadge({ hold, level }: { hold: HoldReason; level: number | null }) {
  // 다시 잇는 중: 엔진에는 붙었는데 이어 열기가 '동시 회차'로 거절돼 다시 시도하는 동안
  if (hold === 'rejoining') return <span className="badge badge-error">회차를 다시 잇는 중</span>
  if (hold === 'taken') return <span className="badge badge-error">다른 창이 이어 받음</span>
  if (hold === 'disconnected') return <span className="badge badge-error">엔진 연결 끊김</span>
  if (hold === 'stale') return <span className="badge badge-error">엔진 응답 없음</span>
  if (level === null) return <span className="badge">입력 대기</span>
  if (level === 0) return <span className="badge badge-warn">음향 입력 없음</span>
  return (
    <span className="badge badge-ok">
      음향 입력 정상
      <span className="level" aria-hidden>
        <span style={{ width: `${Math.round(level * 100)}%` }} />
      </span>
    </span>
  )
}
