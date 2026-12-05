// 애드리브 메모 (12/3 피드백 4번). 보낸 애드리브에 "관객이 웃음" 같은 메모를 짧게 남긴다.
// 이 브라우저에 공연 이름별로 모아 둔다 (다음 회차 · 다음 페어 때 자주 나오는 애드리브를 참고하려고).
// 서버로는 보내지 않는다.

const KEY = 'helper.adlibLog'
/** 오래된 것부터 버림 */
const MAX = 500

export interface AdlibLogEntry {
  show: string
  at: number
  adlib: string
  /** 함께 보낸 원래 대사 */
  line?: string
  memo: string
}

export function loadAdlibLog(): AdlibLogEntry[] {
  try {
    const list = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(list) ? list : []
  } catch {
    return []
  }
}

/** 같은 시각(at)의 기록이 있으면 고치고, 없으면 더한다 */
export function saveAdlibLog(show: string, at: number, adlib: string, line: string | undefined, memo: string) {
  try {
    const list = loadAdlibLog().filter((e) => !(e.show === show && e.at === at))
    list.push({ show, at, adlib, line, memo })
    localStorage.setItem(KEY, JSON.stringify(list.slice(-MAX)))
  } catch {
    // 저장이 막혀 있으면 이번 화면에서만
  }
}
