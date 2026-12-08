// 애드리브 후보: 들린 말을 자막 한 줄 크기로 나눈 것 (12/3 피드백).
// 혁신가분 말: 애드리브에도 꼭 보낼 것과 안 보내도 되는 것이 있으니, 음성인식이 쭉 이어지지 않고 자막대로 잘려 있으면
// 두 번 눌러 간단하게 송출. 그래서 겹쳐 보낸 인식 조각을 이어 붙인 뒤(transcripts.ts) 이렇게 나눈다.
//  - 문장 끝(. ? ! …)에서 나눈다
//  - 문장부호가 없어도(chirp 조각의 절반쯤) 한 줄이 PIECE_MAX_CHARS 를 넘으면 그 앞 단어 사이에서 나눈다
//  - 한 글자짜리("아.", "네?")는 혼자 후보가 되지 않게 다음 후보 앞에 붙인다 (마지막이면 앞 후보 뒤에)

import { mergeWords } from '../transcripts'

/** 후보 한 줄 최대 글자 수 (띄어쓰기 포함). 대본 대사 한 줄이 보통 16자 안팎 */
export const PIECE_MAX_CHARS = 28

const SENTENCE_END = /[.?!…]["'”’)]*$/

/** 문장부호 · 띄어쓰기를 뺀 글자 수 */
const letters = (words: string[]) => words.join('').replace(/[^0-9A-Za-z가-힣]/g, '').length

export interface AdlibPiece {
  text: string
  /** 이어 붙인 단어 중 이 후보의 첫 단어 번호 */
  start: number
  /** 이 후보 다음 단어 번호. 이 후보를 보내면 여기 앞까지를 보낸 것으로 본다 */
  end: number
  /** 이 후보의 마지막 단어가 처음 들어온 인식의 받은 시각 */
  until: number
}

export interface HeardWords {
  words: string[]
  /** 단어마다 처음 들어온 인식의 받은 시각 */
  at: number[]
  /** done 번째 단어부터 나눈 후보 (앞에서 뒤로) */
  pieces: AdlibPiece[]
}

/** heard 를 이어 붙이고, 앞에서 done 개 단어(이미 보낸 것)를 뺀 나머지를 후보로 나눈다 */
export function adlibPieces(heard: { at: number; transcript: string }[], done = 0): HeardWords {
  const merged = mergeWords(heard.map((e) => e.transcript))
  const words = merged.words
  const at = merged.from.map((i) => heard[i].at)

  const spans: [number, number][] = []
  let start = done
  let size = 0
  for (let i = done; i < words.length; i++) {
    const add = (i > start ? 1 : 0) + words[i].length
    if (i > start && size + add > PIECE_MAX_CHARS) {
      spans.push([start, i])
      start = i
      size = words[i].length
    } else size += add
    if (SENTENCE_END.test(words[i])) {
      spans.push([start, i + 1])
      start = i + 1
      size = 0
    }
  }
  if (start < words.length) spans.push([start, words.length])

  // 한 글자짜리는 다음 후보 앞에, 마지막이면 앞 후보 뒤에 붙인다
  const joined: [number, number][] = []
  let carry: number | null = null
  spans.forEach(([a, b], k) => {
    const from = carry ?? a
    carry = null
    if (letters(words.slice(from, b)) >= 2) joined.push([from, b])
    else if (k < spans.length - 1) carry = from
    else if (joined.length > 0) joined[joined.length - 1][1] = b
    else joined.push([from, b])
  })

  const pieces = joined.map(([a, b]) => ({ text: words.slice(a, b).join(' '), start: a, end: b, until: at[b - 1] }))
  return { words, at, pieces }
}
