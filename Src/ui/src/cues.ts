// 자막 큐 데이터. 기준: 수행계획서 (6) 데이터 정의의 Cue.
// 정규화 본문은 엔진(① 큐 시트 로더)이 만들기 때문에 화면에서는 다루지 않는다.

export type CueType = 'dialogue' | 'lyric' | 'sound' | 'blackout' | 'notice'

export interface Cue {
  id: number
  order: number
  type: CueType
  speaker: string
  text: string
}

export const CUE_TYPE_LABEL: Record<CueType, string> = {
  dialogue: '대사',
  lyric: '가사',
  sound: '음향',
  blackout: '암전',
  notice: '안내',
}

const TYPE_ALIASES: Record<string, CueType> = {
  dialogue: 'dialogue', 대사: 'dialogue',
  lyric: 'lyric', 가사: 'lyric',
  sound: 'sound', 음향: 'sound',
  blackout: 'blackout', 암전: 'blackout',
  notice: 'notice', 안내: 'notice',
}

// 자막 서식 (12/3 회의): 괄호 안 인물 이름(휴대폰에서 파란색) · 꺾쇠 안 글자(주황색)는 배우가 말하지 않는 글자.
// 엔진 engine/cue_loader.py spoken_text 와 같은 규칙. 화면에 보이는 글자(text)는 그대로 둔다.
const MARKUP = /\([^()]*\)|（[^（）]*）|<[^<>]*>|＜[^＜＞]*＞|〈[^〈〉]*〉/g

/** 배우가 말하는 글자만 (괄호 · 꺾쇠 안 서식을 뺌). "(민수) 안녕" → "안녕" */
export const spokenText = (text: string) => text.replace(MARKUP, ' ').replace(/\s+/g, ' ').trim()

/** 대사 · 가사인데 서식을 빼면 말할 글자가 없는 줄(예: "<음악: 제목>")은 안내로 (엔진도 추적하지 않음) */
const trackedType = (type: CueType, text: string): CueType =>
  (type === 'dialogue' || type === 'lyric') && !/[0-9A-Za-z가-힣]/.test(spokenText(text)) ? 'notice' : type

/** 큐 CSV 열 (임시). 데이터 담당과 열이 확정되면 여기를 고친다. */
export const CUE_CSV_COLUMNS = ['id', 'order', 'type', 'speaker', 'text'] as const

/** 따옴표("...")와 줄바꿈이 들어간 칸까지 처리하는 CSV 파서 */
export function parseCsv(source: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let field = ''
  let quoted = false
  const text = source.replace(/^﻿/, '')

  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        field += '"'
        i++
      } else if (ch === '"') {
        quoted = false
      } else {
        field += ch
      }
    } else if (ch === '"') {
      quoted = true
    } else if (ch === ',') {
      row.push(field)
      field = ''
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i++
      row.push(field)
      rows.push(row)
      row = []
      field = ''
    } else {
      field += ch
    }
  }
  if (field !== '' || row.length > 0) {
    row.push(field)
    rows.push(row)
  }
  return rows.filter((r) => r.some((cell) => cell.trim() !== ''))
}

/** 큐 CSV를 읽어 Cue 목록으로. 형식이 틀리면 줄 번호와 함께 Error를 던진다. */
export function parseCueCsv(source: string): Cue[] {
  const [header, ...body] = parseCsv(source)
  if (!header) throw new Error('빈 파일입니다.')

  const index = Object.fromEntries(header.map((name, i) => [name.trim(), i]))
  const missing = CUE_CSV_COLUMNS.filter((name) => !(name in index))
  if (missing.length > 0) {
    throw new Error(`필요한 열이 없습니다: ${missing.join(', ')}`)
  }
  if (body.length === 0) throw new Error('대본 줄이 없습니다. 제목 줄 아래에 대사를 넣어 주세요')

  const seen = new Set<number>()
  return body
    .map((cells, i) => {
      const line = i + 2
      const get = (name: (typeof CUE_CSV_COLUMNS)[number]) => (cells[index[name]] ?? '').trim()
      const id = Number(get('id'))
      const order = Number(get('order'))
      const type = TYPE_ALIASES[get('type')]
      if (get('id') === '' || !Number.isInteger(id)) throw new Error(`${line}번째 줄: id가 숫자가 아닙니다.`)
      // 번호가 겹치면 송출 · 위치 맞추기가 다른 줄로 갈 수 있음 (자막 JSON 과 같은 규칙)
      if (seen.has(id)) throw new Error(`${line}번째 줄: 앞에서 이미 나온 id(${id})입니다.`)
      seen.add(id)
      if (!Number.isInteger(order)) throw new Error(`${line}번째 줄: order가 숫자가 아닙니다.`)
      if (!type) throw new Error(`${line}번째 줄: 알 수 없는 유형 "${get('type')}"`)
      return { id, order, type: trackedType(type, get('text')), speaker: get('speaker'), text: get('text') }
    })
    .sort((a, b) => a.order - b.order)
}

/**
 * 대본 파일의 바이트 → 글자. 한국어 엑셀에서 'CSV'로 저장하면 UTF-8 이 아니라 CP949 라서, UTF-8 로 못 읽으면 CP949 로 읽는다.
 * 그래도 못 읽으면 깨진 글자로 열지 않고 Error 를 던진다 (예전에는 깨진 채 열려서 추적이 안 됐음).
 */
export function decodeCueFile(bytes: Uint8Array): string {
  const utf16 = bytes[0] === 0xff && bytes[1] === 0xfe ? 'utf-16le' : bytes[0] === 0xfe && bytes[1] === 0xff ? 'utf-16be' : null
  // 브라우저의 'euc-kr' 은 CP949 와 같다 (옛 완성형에 없는 글자까지)
  for (const encoding of utf16 ? [utf16] : ['utf-8', 'euc-kr']) {
    try {
      return new TextDecoder(encoding, { fatal: true }).decode(bytes)
    } catch {
      // 이 인코딩이 아님
    }
  }
  throw new Error("글자를 읽을 수 없는 파일입니다. 엑셀이면 'CSV UTF-8(쉼표로 분리)'로 저장한 뒤 다시 골라 주세요")
}

/** 큐 파일의 최대 글자 수. 엔진(server/main.py CUE_CSV_MAX)과 같게. 넘는 것을 보내면 엔진이 연결을 끊으므로 고를 때 알려 준다 */
export const CUE_FILE_MAX = 600_000

/** 대본 한 줄(화자와 합쳐)의 최대 글자 수. 엔진(server/main.py CUE_LINE_MAX)과 같게. 보내는 줄은 관객 휴대폰 모두에 가고, 이보다 길면
 *  대개 CSV 의 따옴표가 빠져 여러 줄이 한 칸에 들어간 것이다. 지금까지 쓴 대본에서 가장 긴 줄은 58글자 */
export const CUE_LINE_MAX = 1000

/** 큐 파일 내용 → Cue 목록. "{"로 시작하면 오롯플래닛 자막 파일(JSON), 아니면 CSV. */
export function parseCueFile(source: string): Cue[] {
  if (source.length > CUE_FILE_MAX) throw new Error(`파일이 너무 큽니다 (${CUE_FILE_MAX / 10_000}만 글자까지). 대본 파일이 맞는지 확인해 주세요`)
  const cues = /^[﻿\s]*\{/.test(source) ? parseSubtitleJson(source) : parseCueCsv(source)
  const long = cues.find((c) => c.speaker.length + c.text.length > CUE_LINE_MAX)
  if (long) {
    throw new Error(`#${long.id} 줄이 너무 깁니다 (${CUE_LINE_MAX.toLocaleString('ko')}글자까지). 그 줄이나 앞줄에 따옴표(")가 빠지지 않았는지 확인해 주세요`)
  }
  return cues
}

/** 자막 파일 한 줄 (오롯플래닛 형식). type, speaker는 우리가 더해 쓰는 칸 (가사 줄에 type을 적으면 노래 구간에서 이탈 알림을 끔) */
interface SubtitleLine {
  idx?: unknown
  subtitles?: { lang?: unknown; text?: unknown }[]
  type?: unknown
  speaker?: unknown
}

/**
 * 오롯플래닛 자막 파일(JSON)을 Cue 목록으로. 엔진 engine/cue_loader.py parse_subtitle_json과 같은 규칙.
 * - idx를 큐 번호로 씀 (송출 신호 index의 subtitle_idx와 같은 번호). 순서는 파일 순서
 * - 추적 대사는 lang(기본 kor) 문장. 비어 있으면 안내(notice)로 둬서 추적하지 않음
 * - 유형, 화자가 없으면 대사로 봄
 */
export function parseSubtitleJson(source: string, lang = 'kor'): Cue[] {
  let data: unknown
  try {
    data = JSON.parse(source.replace(/^﻿/, ''))
  } catch (e) {
    throw new Error(`자막 파일(JSON)을 읽을 수 없습니다: ${e instanceof Error ? e.message : String(e)}`)
  }
  const contents = (data as { contents?: unknown } | null)?.contents
  if (!Array.isArray(contents) || contents.length === 0) throw new Error('자막 파일에 "contents" 목록이 없습니다.')

  const seen = new Set<number>()
  const cues = contents.map((item: SubtitleLine, i): Cue => {
    const n = i + 1
    const idx = item?.idx
    if (typeof idx !== 'number' || !Number.isInteger(idx)) throw new Error(`${n}번째 자막: idx가 숫자가 아닙니다.`)
    if (seen.has(idx)) throw new Error(`${n}번째 자막: 앞에서 이미 나온 idx(${idx})입니다.`)
    seen.add(idx)
    const sub = (Array.isArray(item.subtitles) ? item.subtitles : []).find((s) => s?.lang === lang)
    const text = String(sub?.text ?? '').trim()
    const rawType = String(item.type ?? '').trim()
    const type = rawType ? TYPE_ALIASES[rawType] : text ? 'dialogue' : 'notice'
    if (!type) throw new Error(`${n}번째 자막 (idx ${idx}): 알 수 없는 유형 "${rawType}"`)
    return { id: idx, order: n, type: trackedType(type, text), speaker: String(item.speaker ?? '').trim(), text }
  })
  if (!cues.some((c) => c.text)) throw new Error(`자막 파일에 ${lang} 문장이 없습니다 (위치 추적에 쓰는 언어).`)
  return cues
}
