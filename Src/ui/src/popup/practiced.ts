// 1분 연습을 끝까지 해 봤는지 (이 브라우저에만). 해 봤으면 시작 화면에서 연습 버튼을 작게 보여 준다

const KEY = 'helper.practiced'

export function hasPracticed(): boolean {
  try {
    return localStorage.getItem(KEY) !== null
  } catch {
    return false
  }
}

export function markPracticed() {
  try {
    localStorage.setItem(KEY, '1')
  } catch {
    // 저장이 막혀 있으면 다음에도 연습 버튼이 크게 보일 뿐
  }
}
