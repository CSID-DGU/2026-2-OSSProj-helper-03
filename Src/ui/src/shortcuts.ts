// 보조 화면 단축키 공통. 글자를 쓰는 칸(입력칸, 큐 번호 칸, 애드리브 글 칸)에서는 단축키를 쓰지 않는다.
// 밝기 막대(range)는 글자 칸이 아니라서 단축키가 그대로 쓰인다.

export const typing = (el: EventTarget | null) =>
  el instanceof HTMLElement &&
  ((el instanceof HTMLInputElement && el.type !== 'range') || el.tagName === 'TEXTAREA' || el.isContentEditable)

/** 단축키로 처리할 키 누름인가 (꾹 누름 반복, 조합키, 글자 칸 입력은 뺌) */
export const shortcutEvent = (e: KeyboardEvent) =>
  !e.repeat && !e.altKey && !e.ctrlKey && !e.metaKey && !typing(e.target)

/** 화면에 보여 주는 단축키 안내 */
export const SHORTCUT_HELP = [
  ['Space', '추천 큐 송출'],
  ['↓', '다음 줄 송출'],
  ['↑', '앞 줄 송출'],
  ['A', '자동 켜기/끄기'],
  ['Esc', '자동 끄기'],
  ['G', '큐 번호로 가기'],
  ['X', '이탈 알림 닫기'],
] as const
