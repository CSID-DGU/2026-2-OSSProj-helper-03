// 1분 연습 (12/16). 사용성 평가에서 '처음 봐도 쓰는 법을 안다'가 가장 낮아서, 시작 화면에서 바로 눌러 볼 수 있게 한다.
// 실제 팝업 화면(PopupScreen)을 그대로 쓰고 엔진이 보내는 것만 여기서 만든다: 엔진 연결 · 접속 코드가 없어도 되고,
// 음성인식 요금이 안 나가고, 관객 화면에도 안 나간다. 보낸 애드리브도 기록(adlibLog)에 남기지 않는다.
// 위에 붙은 안내가 한 번에 한 가지씩 시키고, 시킨 것을 하면 다음으로 넘어간다 (사용성 평가 '같이 해 보기'와 같은 순서).

import { useMemo, useState } from 'react'
import sampleCsv from '../../mock/sample_cues.csv?raw'
import { parseCueFile } from '../cues'
import type { EngineState } from '../useEngine'
import { PopupScreen } from './PopupScreen'
import { markPracticed } from './practiced'

type Step = 'look' | 'send' | 'return' | 'clear' | 'listen' | 'done'
const STEPS: Step[] = ['look', 'send', 'return', 'clear', 'listen', 'done']

/** 단계마다 배우가 있는 줄 (샘플 대본의 몇 번째 줄인지) */
const LINE: Record<Step, number> = { look: 2, send: 3, return: 4, clear: 5, listen: 6, done: 6 }
/** 대본에 없는 말 (인식된 글자) */
const HEARD: Partial<Record<Step, string>> = {
  send: '어, 우산이 또 뒤집어졌네. 산 지 일주일밖에 안 됐는데.',
  clear: '어, 어디까지 했지?',
}

export function PracticeScreen({ onDone }: { onDone: () => void }) {
  const [cues] = useState(() => parseCueFile(sampleCsv))
  const [startedAt] = useState(() => Date.now())
  /** 지금 단계, 그 단계가 시작된 시각, 몇 번째로 시작한 단계인지, 보낼 말을 지워서 다시 띄웠는지 */
  const [{ step, at, run, again }, setStage] = useState<{ step: Step; at: number; run: number; again: boolean }>({
    step: 'look',
    at: startedAt,
    run: 0,
    again: false,
  })
  const [listening, setListening] = useState(true)
  const [auto, setAuto] = useState(false)
  const [sentText, setSentText] = useState('')

  // 같은 단계로 가면 그 단계를 처음부터: 애드리브 카드가 새로 시작해서 들린 말이 안내대로 다시 보인다
  const go = (next: Step, cleared = false) => {
    if (next === 'done') markPracticed()
    setStage({ step: next, at: Date.now(), run: run + 1, again: cleared })
  }

  const engine = useMemo<EngineState>(() => {
    const cueId = cues[LINE[step]].id
    const heard = HEARD[step]
    const returned = step === 'return'
    return {
      connection: 'open',
      opens: 1,
      position: { type: 'position.update', cue_id: cueId, confidence: 1, latency_ms: 0 },
      passedIds: [],
      deviation:
        heard || returned
          ? { type: 'deviation.alert', deviation_type: 'adlib', since: at, return_cue_id: returned ? cueId : null }
          : null,
      // 실제 회차의 '복귀' 강조는 10초 뒤 꺼지지만, 연습은 안내를 읽는 동안 그대로 둔다 (Infinity = 아직 10초가 안 지남)
      deviationAt: returned ? Infinity : heard ? at : null,
      deviationLog: [],
      recognitionLog: heard ? [{ at: at + 1, heardAt: at + 1, cueId, confidence: 0, transcript: heard }] : [],
      input: null,
      onAir: null,
      lastMessageAt: null,
      error: null,
    }
  }, [cues, step, at])

  /** 들린 말이 떠야 하는 단계인데 음성인식을 멈춰 둠 */
  const muted = !listening && HEARD[step] !== undefined

  const coach = (
    <section className="pp-coach" aria-label="연습 안내" aria-live="polite">
      <header>
        <strong>
          연습 {STEPS.indexOf(step) + 1} / {STEPS.length}
        </strong>
        {step !== 'done' && (
          <button className="pp-link" onClick={onDone}>
            그만하기
          </button>
        )}
      </header>
      {step === 'look' && (
        <>
          <p>아래 칸에 배우가 지금 하는 대사와 다음 대사가 나와요. 송출 프로그램에서는 앞의 번호(#)로 찾으면 돼요.</p>
          <button className="pp-coach-go" onClick={() => go('send')}>
            다음
          </button>
        </>
      )}
      {muted && (
        <p>
          음성인식을 멈춰서 들린 말이 안 보여요. <b>음성인식 다시 켜기</b>를 누르세요.
        </p>
      )}
      {step === 'send' && !muted && (
        <p>
          {again ? '지웠어요. 이번에는 보내 볼 차례라 다시 띄웠어요.' : '배우가 대본에 없는 말을 했어요.'} <b>보낼 말을 누르고</b>, 생긴 입력칸을 눌러 [ ] 안에 배우 이름을 쓴 뒤 <b>Enter</b>를
          누르세요. 이름은 비워 둬도 돼요.
        </p>
      )}
      {step === 'return' && (
        <>
          <p>관객 화면에는 이렇게 나가요. 배우가 대본으로 돌아오면 아래처럼 '복귀'와 번호가 보여요.</p>
          <p className="pp-coach-sent">{sentText}</p>
          <button className="pp-coach-go" onClick={() => go('clear')}>
            다음
          </button>
        </>
      )}
      {step === 'clear' && !muted && (
        <p>
          이번 말은 관객에게 안 보내도 돼요. <b>지우기</b>를 누르세요.
        </p>
      )}
      {step === 'listen' &&
        (listening ? (
          <p>
            한동안 들을 필요가 없으면 <b>음성인식 멈추기</b>를 누르세요.
          </p>
        ) : (
          <p>
            멈췄어요. 멈춘 동안에는 애드리브가 안 떠요. <b>음성인식 다시 켜기</b>를 누르세요.
          </p>
        ))}
      {step === 'done' && (
        <>
          <p>끝이에요. 애드리브가 안 떴는데 보낼 말이 있으면 '직접 쓰기'를 누르면 돼요.</p>
          <button className="pp-coach-go" onClick={onDone}>
            시작 화면으로
          </button>
        </>
      )}
    </section>
  )

  return (
    <PopupScreen
      showName="연습"
      cues={cues}
      input="mic"
      startedAt={startedAt}
      engine={engine}
      listening={listening}
      onListen={(on) => {
        setListening(on)
        if (on && step === 'listen') go('done')
        // 들린 말이 있는 단계: 고르던 말이나 열어 둔 '직접 쓰기'가 남아 안내와 어긋나지 않게
        else if (HEARD[step] !== undefined) go(step)
      }}
      onSendSubtitle={(text) => {
        setSentText(text)
        if (step === 'send') go('return')
        else if (step === 'clear') go('listen')
        return true
      }}
      onSay={() => {}}
      onEnd={onDone}
      onTeamView={() => {}}
      autoSend={auto}
      autoHold={auto ? { why: '연습에서는 안 나가요' } : null}
      onAuto={setAuto}
      adlibConsumedAt={0}
      poppedOut={false}
      popoutBlocked={false}
      onPopout={() => {}}
      onPopin={() => {}}
      practice={{
        step: `${step}-${run}`,
        coach,
        onClear: () => {
          if (step === 'clear') go('listen')
          else if (step === 'send') go('send', !muted) // 지우면 보낼 말이 없어서 안내대로 할 수 없었음 (12/23)
        },
      }}
    />
  )
}
