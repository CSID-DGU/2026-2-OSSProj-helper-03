// 대본 파일 읽기 (src/cues.ts). 엔진 engine/cue_loader.py 와 같은 규칙

import { describe, expect, it } from 'vitest'
import sampleCsv from '../mock/sample_cues.csv?raw'
import { CUE_LINE_MAX, decodeCueFile, parseCsv, parseCueCsv, parseCueFile, parseSubtitleJson, spokenText } from '../src/cues'

const HEAD = 'id,order,type,speaker,text\n'
const json = (contents: unknown) => JSON.stringify({ contents })
const kor = (text: string) => [{ lang: 'eng', text: 'hello' }, { lang: 'kor', text }]

describe('한 줄 길이', () => {
  it('화자와 합쳐 1,000글자까지 읽고, 넘으면 어느 줄인지 알려 준다 (CSV, 자막 파일)', () => {
    const at = (n: number) => ['하나', '가'.repeat(n - 2)]
    const csv = (n: number) => parseCueFile(`${HEAD}5,1,대사,${at(n).join(',')}`)
    const sub = (n: number) => parseCueFile(json([{ idx: 5, speaker: at(n)[0], subtitles: kor(at(n)[1]) }]))
    for (const read of [csv, sub]) {
      expect(read(CUE_LINE_MAX)).toHaveLength(1)
      expect(() => read(CUE_LINE_MAX + 1)).toThrow('#5 줄이 너무 깁니다 (1,000글자까지)')
    }
  })
})

describe('CSV', () => {
  it('따옴표 안의 쉼표 · 따옴표 · 줄바꿈, CRLF, BOM, 빈 줄을 처리한다', () => {
    expect(parseCsv('\uFEFFa,b\r\n"쉼표, 있음","그가 ""응"" 했다"\r\n\r\n"두\n줄",끝')).toEqual([
      ['a', 'b'],
      ['쉼표, 있음', '그가 "응" 했다'],
      ['두\n줄', '끝'],
    ])
  })

  it('한글 · 영어 유형을 같은 것으로 읽고 order 순서로 놓는다. 열 순서는 달라도 된다', () => {
    const cues = parseCueCsv('text,speaker,type,order,id\n둘째,하나,dialogue,2,20\n첫째,,음향,1,10\n')
    expect(cues).toEqual([
      { id: 10, order: 1, type: 'sound', speaker: '', text: '첫째' },
      { id: 20, order: 2, type: 'dialogue', speaker: '하나', text: '둘째' },
    ])
  })

  it('말할 글자가 없는 대사 · 가사 줄은 안내로 읽는다 (추적하지 않음)', () => {
    const types = parseCueCsv(`${HEAD}1,1,대사,,<음악: 저녁>\n2,2,가사,,(하나)\n3,3,대사,,(하나) 응\n4,4,대사,,...`).map((c) => c.type)
    expect(types).toEqual(['notice', 'notice', 'dialogue', 'notice'])
  })

  it('틀린 파일은 몇 번째 줄이 왜 틀렸는지 알려 준다', () => {
    expect(() => parseCueCsv('')).toThrow('빈 파일')
    expect(() => parseCueCsv('id,order,text\n1,1,응')).toThrow('필요한 열이 없습니다: type, speaker')
    expect(() => parseCueCsv(`${HEAD}1,1,대사,,응\nx,2,대사,,응`)).toThrow('3번째 줄: id')
    expect(() => parseCueCsv(`${HEAD}1,1.5,대사,,응`)).toThrow('2번째 줄: order')
    expect(() => parseCueCsv(`${HEAD}1,1,춤,,응`)).toThrow('2번째 줄: 알 수 없는 유형 "춤"')
    expect(() => parseCueCsv(`${HEAD}7,1,대사,,응\n8,2,대사,,응\n7,3,대사,,그래`)).toThrow('4번째 줄: 앞에서 이미 나온 id(7)')
    expect(() => parseCueCsv(`${HEAD},1,대사,,응`)).toThrow('2번째 줄: id가 숫자가 아닙니다')
  })

  it('샘플 대본(1분 연습 · 모의 서버가 씀)을 읽는다', () => {
    const cues = parseCueFile(sampleCsv)
    expect(cues).toHaveLength(30)
    expect(cues[0].id).toBe(101)
  })
})

describe('자막 JSON', () => {
  it('idx 를 큐 번호로, 파일 순서를 순서로, kor 문장을 대사로 읽는다', () => {
    const source = json([
      { idx: 7, subtitles: kor(' 안녕 ') },
      { idx: 3, subtitles: kor('라라'), type: '가사', speaker: '하나' },
      { idx: 9, subtitles: [{ lang: 'eng', text: 'only english' }] },
    ])
    expect(parseSubtitleJson(source)).toEqual([
      { id: 7, order: 1, type: 'dialogue', speaker: '', text: '안녕' },
      { id: 3, order: 2, type: 'lyric', speaker: '하나', text: '라라' },
      { id: 9, order: 3, type: 'notice', speaker: '', text: '' },
    ])
  })

  it('{ 로 시작하면 JSON 으로 읽는다 (앞에 BOM · 빈칸이 있어도)', () => {
    expect(parseCueFile(`\uFEFF \n${json([{ idx: 1, subtitles: kor('안녕') }])}`)[0].text).toBe('안녕')
  })

  it('틀린 파일은 까닭을 알려 준다', () => {
    expect(() => parseCueFile('{')).toThrow('읽을 수 없습니다')
    expect(() => parseCueFile('{}')).toThrow('"contents" 목록이 없습니다')
    expect(() => parseCueFile(json([{ idx: '1' }]))).toThrow('1번째 자막: idx')
    expect(() => parseCueFile(json([{ idx: 1 }, { idx: 1 }]))).toThrow('2번째 자막: 앞에서 이미 나온 idx(1)')
    expect(() => parseCueFile(json([{ idx: 1, type: '춤' }]))).toThrow('알 수 없는 유형 "춤"')
    expect(() => parseCueFile(json([{ idx: 1, subtitles: [{ lang: 'eng', text: 'hi' }] }]))).toThrow('kor 문장이 없습니다')
  })
})

it('spokenText 는 괄호 · 꺾쇠 안 서식을 뺀 말만 남긴다', () => {
  expect(spokenText('(하나) 안녕 <웃으며>  잘 있었어')).toBe('안녕 잘 있었어')
  expect(spokenText('（두리）＜작게＞〈멀리서〉응')).toBe('응')
})

describe('파일 글자 읽기', () => {
  const bytes = (...parts: (string | number[])[]) => Uint8Array.from(parts.flatMap((p) => (typeof p === 'string' ? [...new TextEncoder().encode(p)] : p)))
  /** '하나,안녕' 을 한국어 엑셀의 기본 CSV 로 저장했을 때의 바이트 */
  const CP949 = [0xc7, 0xcf, 0xb3, 0xaa, 0x2c, 0xbe, 0xc8, 0xb3, 0xe7]

  it('UTF-8 (BOM 있든 없든) 과 UTF-16 을 읽는다', () => {
    expect(decodeCueFile(bytes('하나,안녕'))).toBe('하나,안녕')
    expect(decodeCueFile(bytes([0xef, 0xbb, 0xbf], '하나,안녕'))).toBe('하나,안녕')
    expect(decodeCueFile(bytes([0xff, 0xfe, 0x58, 0xd5, 0x2c, 0x00]))).toBe('하,')
    expect(decodeCueFile(bytes([0xfe, 0xff, 0xd5, 0x58, 0x00, 0x2c]))).toBe('하,')
  })

  // Node 의 해석기는 옛 완성형에 있는 글자만 읽는다. 브라우저는 '뷁' 같은 글자까지 읽는 것을 Chrome 으로 따로 봄 (12/23)
  it('UTF-8 이 아니면 한국어 윈도우 인코딩(CP949)으로 읽는다', () => {
    expect(decodeCueFile(bytes(CP949))).toBe('하나,안녕')
  })

  it('어느 쪽으로도 못 읽으면 깨진 글자로 열지 않고 알려 준다', () => {
    expect(() => decodeCueFile(bytes([0x89], 'PNG', [0xff, 0x00, 0xff]))).toThrow('글자를 읽을 수 없는 파일입니다')
  })
})
