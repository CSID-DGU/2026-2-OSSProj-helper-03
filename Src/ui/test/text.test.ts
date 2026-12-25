// 글자 · 목록을 다루는 작은 함수들

import { afterEach, describe, expect, it } from 'vitest'
import { adlibSubtitle, cleanAdlib, NAME_SLOT } from '../src/adlibText'
import { audienceUrl } from '../src/audienceLink'
import { AVAILABLE_INPUTS, INPUT_OPTIONS, isBrowserInput, wireInput } from '../src/inputs'
import { adlibPieces, PIECE_MAX_CHARS } from '../src/popup/adlibPieces'
import { parseServerMessage } from '../src/protocol'
import { shortFollowers } from '../src/shortLines'
import { shortcutEvent, teamShortcuts, typing } from '../src/shortcuts'
import { blockText, songBlock, subtitleText, subtitleTone } from '../src/subtitleText'
import { formatElapsed } from '../src/time'
import { mergeTranscripts, mergeWords } from '../src/transcripts'
import { cue, CUES } from './fixtures'

const ids = (cues: { id: number }[]) => cues.map((c) => c.id)

describe('애드리브 자막 글자 (adlibText)', () => {
  it('비워 둔 이름 칸만 지우고, 쓴 이름은 남긴다', () => {
    expect(cleanAdlib(`${NAME_SLOT}우산이 없네`)).toBe('우산이 없네')
    expect(cleanAdlib('  [  ]  우산이 없네 ')).toBe('우산이 없네')
    expect(cleanAdlib('[하나] 우산이 없네')).toBe('[하나] 우산이 없네')
    expect(cleanAdlib(NAME_SLOT)).toBe('')
  })

  it('원래 대사가 있으면 그 아래 줄에 붙인다', () => {
    expect(adlibSubtitle('[] 우산이 없네', CUES[1])).toBe('[하나] 오늘은 바람이 많이 부네\n우산이 없네')
    expect(adlibSubtitle('[] 우산이 없네')).toBe('우산이 없네')
  })
})

describe('관객 자막 글자 (subtitleText)', () => {
  it('대사는 [화자], 가사는 ♪ 로 감싸고, 음향 · 안내는 그대로', () => {
    expect(subtitleText(cue(1, 'dialogue', '응', '하나'))).toBe('[하나] 응')
    expect(subtitleText(cue(1, 'dialogue', '응'))).toBe('응')
    expect(subtitleText(cue(1, 'lyric', '♪ 라라'))).toBe('♪ 라라 ♪')
    expect(subtitleText(cue(1, 'lyric', '라라 ♪'))).toBe('♪ 라라 ♪')
    expect(subtitleText(cue(1, 'sound', '(바람 소리)'))).toBe('(바람 소리)')
  })

  it('음향만 주황(desc)', () => {
    expect((['dialogue', 'lyric', 'sound', 'notice', 'blackout'] as const).map((t) => subtitleTone(cue(1, t, '글')))).toEqual([
      'line', 'line', 'desc', 'line', 'line',
    ])
  })

  /** 가사 n 줄 (앞뒤에 대사 하나씩) 을 묶음으로 나눈 크기 */
  const blocks = (n: number) => {
    const cues = [cue(1, 'dialogue', '앞'), ...Array.from({ length: n }, (_, i) => cue(i + 2, 'lyric', '라')), cue(n + 2, 'dialogue', '뒤')]
    const sizes: number[] = []
    for (let id = 2; id < n + 2; ) {
      const block = songBlock(cues, id)
      expect(block[0].id).toBe(id)
      for (const c of block) expect(ids(songBlock(cues, c.id))).toEqual(ids(block)) // 묶음 안 어느 줄로 찾아도 같은 묶음
      sizes.push(block.length)
      id += block.length
    }
    return sizes
  }

  it('이어진 가사를 3 ~ 4줄씩 고르게 묶는다', () => {
    expect([1, 3, 4, 5, 6, 7, 8, 9, 11].map(blocks)).toEqual([[1], [3], [4], [3, 2], [3, 3], [4, 3], [4, 4], [3, 3, 3], [4, 4, 3]])
  })

  it('가사가 아니면 그 줄 하나, 없는 번호면 빈 목록', () => {
    expect(ids(songBlock(CUES, 5))).toEqual([5])
    expect(songBlock(CUES, 999)).toEqual([])
    expect(blockText(songBlock(CUES, 10))).toBe('♪ 바람이 부는 저녁에 ♪\n♪ 따뜻한 차를 마시고 ♪\n♪ 너와 나란히 앉아서 ♪')
  })
})

describe('곧 나올 짧은 줄 (shortLines)', () => {
  const cues = [
    cue(1, 'dialogue', '정말 그렇게 생각하는 거야'),
    cue(2, 'dialogue', '응'),
    cue(3, 'sound', '(문 소리)'),
    cue(4, 'dialogue', '(두리) 다섯글자야'), // 이름을 빼면 5음절
    cue(5, 'dialogue', '아니'),
    cue(6, 'dialogue', '여섯글자예요'),
    cue(7, 'dialogue', '응'),
    cue(8, 'lyric', '라라'),
  ]
  it('5음절 이하 대사를 2줄까지, 상황 설명 줄은 건너뛰고 찾는다', () => {
    expect(ids(shortFollowers(cues, 1))).toEqual([2, 4])
    expect(ids(shortFollowers(cues, 4))).toEqual([5])
  })
  it('긴 대사 · 가사 앞에서 멈추고, 위치를 모르면 없다', () => {
    expect(shortFollowers(cues, 5)).toEqual([])
    expect(shortFollowers(cues, 7)).toEqual([])
    expect(shortFollowers(cues, null)).toEqual([])
    expect(shortFollowers(cues, 999)).toEqual([])
  })
})

describe('들린 말 이어 붙이기 (transcripts)', () => {
  it('겹쳐 받은 말은 한 번만 넣는다', () => {
    expect(mergeTranscripts(['우산을 어디에 두고', '어디에 두고 왔는지 모르겠어'])).toBe('우산을 어디에 두고 왔는지 모르겠어')
    expect(mergeTranscripts(['우산을 두고 왔어.', '우산을 두고 왔어'])).toBe('우산을 두고 왔어.')
    expect(mergeTranscripts(['우산이 없네', '차나 마시자'])).toBe('우산이 없네 차나 마시자')
  })
  it('조각 끝에서 잘린 단어는 뒤 조각의 온전한 단어로 바꾼다', () => {
    expect(mergeTranscripts(['우산을 어디에 두고 왔는', '우산을 어디에 두고 왔는데 어쩌지'])).toBe('우산을 어디에 두고 왔는데 어쩌지')
  })
  it('단어마다 처음 들어온 조각 번호를 준다', () => {
    expect(mergeWords(['우산을 어디에 두고', '어디에 두고 왔지'])).toEqual({ words: ['우산을', '어디에', '두고', '왔지'], from: [0, 0, 0, 1] })
  })
})

describe('애드리브 후보 나누기 (adlibPieces)', () => {
  const heard = (...parts: string[]) => parts.map((transcript, i) => ({ at: 100 + i, transcript }))
  const texts = (...parts: string[]) => adlibPieces(heard(...parts)).pieces.map((p) => p.text)

  it('문장 끝에서 나누고, 후보가 끝나는 인식 시각을 준다', () => {
    const { pieces } = adlibPieces(heard('우산이 없네. 어디 갔지?', '어디 갔지? 아까 봤는데'))
    expect(pieces).toEqual([
      { text: '우산이 없네.', start: 0, end: 2, until: 100 },
      { text: '어디 갔지?', start: 2, end: 4, until: 100 },
      { text: '아까 봤는데', start: 4, end: 6, until: 101 },
    ])
  })

  it('문장부호가 없어도 한 줄이 28자를 넘지 않게 단어 사이에서 나눈다', () => {
    const long = '바람이 너무 불어서 우산이 뒤집어졌는데 새로 산 지 일주일도 안 됐단 말이야 정말'
    const got = texts(long)
    expect(got.length).toBeGreaterThan(1)
    expect(got.join(' ')).toBe(long)
    for (const t of got) expect(t.length).toBeLessThanOrEqual(PIECE_MAX_CHARS)
  })

  it('한 글자짜리는 다음 후보 앞에, 마지막이면 앞 후보 뒤에 붙인다', () => {
    expect(texts('아. 우산이 없네. 네?')).toEqual(['아. 우산이 없네. 네?'])
    expect(texts('아.')).toEqual(['아.'])
  })

  it('이미 보낸 단어(done) 뒤부터 나눈다', () => {
    expect(adlibPieces(heard('우산이 없네. 어디 갔지?'), 2).pieces.map((p) => [p.text, p.start])).toEqual([['어디 갔지?', 2]])
    expect(adlibPieces([]).pieces).toEqual([])
  })
})

describe('단축키 (shortcuts)', () => {
  afterEach(() => {
    teamShortcuts.on = true
    document.body.replaceChildren()
  })
  const element = (html: string) => {
    document.body.innerHTML = html
    return document.body.firstElementChild!
  }
  /** 그 자리에서 누른 키를 단축키로 볼지 */
  const pressed = (target: Element, init: KeyboardEventInit = {}) => {
    let got: boolean | undefined
    const on = (e: KeyboardEvent) => (got = shortcutEvent(e))
    window.addEventListener('keydown', on, { once: true })
    target.dispatchEvent(new KeyboardEvent('keydown', { code: 'Space', bubbles: true, ...init }))
    return got
  }

  it('글자를 쓰는 칸에서는 안 쓰고, 버튼 · 밝기 막대에서는 쓴다', () => {
    expect(typing(element('<input>'))).toBe(true)
    expect(typing(element('<textarea></textarea>'))).toBe(true)
    // jsdom 에는 isContentEditable 이 없어서 false 대신 undefined
    expect(typing(element('<input type="range">'))).toBeFalsy()
    expect(typing(element('<button></button>'))).toBeFalsy()
    expect(typing(null)).toBe(false)
    expect(pressed(element('<input>'))).toBe(false)
    expect(pressed(element('<button></button>'))).toBe(true)
  })

  it('꾹 누름 반복 · 조합키 · 팝업을 보는 동안에는 안 쓴다', () => {
    expect(pressed(document.body, { repeat: true })).toBe(false)
    for (const key of ['altKey', 'ctrlKey', 'metaKey']) expect(pressed(document.body, { [key]: true })).toBe(false)
    teamShortcuts.on = false
    expect(pressed(document.body)).toBe(false)
  })
})

it('관객 화면 주소에는 접속 코드 같은 쿼리와 # 뒤가 들어가지 않는다 (audienceLink)', () => {
  window.history.replaceState(null, '', '/ui/?code=secret&view=x#hash')
  expect(audienceUrl()).toBe(`${window.location.origin}/ui/?view=audience`)
  window.history.replaceState(null, '', '/')
})

it('경과 시간 표시 (time)', () => {
  expect([-5, 0, 999, 61_000, 3_599_999, 3_600_000, 3_725_000].map(formatElapsed)).toEqual([
    '0:00', '0:00', '0:00', '1:01', '59:59', '1:00:00', '1:02:05',
  ])
})

it('브라우저 소리 입력은 엔진에 browser 로 보낸다 (inputs)', () => {
  expect(AVAILABLE_INPUTS).toEqual(INPUT_OPTIONS.map((o) => o.choice))
  expect(AVAILABLE_INPUTS.map(wireInput)).toEqual(['file', 'mic', 'text', 'browser', 'browser'])
  expect(AVAILABLE_INPUTS.filter(isBrowserInput)).toEqual(['browser-mic', 'browser-file'])
})

it('엔진 메시지가 아니면 null (protocol)', () => {
  expect(parseServerMessage('{"type":"input.status","audio_level":1,"segment":"song"}')).toMatchObject({ segment: 'song' })
  for (const raw of ['', 'null', '3', '[]', '{}', '{"type":"session.start"}']) expect(parseServerMessage(raw)).toBeNull()
})
