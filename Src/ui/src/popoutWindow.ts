// 팝업 화면을 작은 창으로 따로 띄우기 (12/10: 팝업 화면과 팀 화면을 같이 보고 싶다는 요청).
// 같은 주소를 창 두 개로 열면 회차 · 마이크 · 음성인식이 둘이 되므로, 빈 창을 하나 열고 이 창에서 돌아가는 팝업 화면을
// 그 창 안에 그린다 (App.tsx 가 팝업 화면이 든 상자를 그 창으로 옮김). 회차 · 소리 · 엔진 연결은 원래 창 하나가 그대로 맡는다.
// 빈 창에는 주소가 없어서 접속 코드도 보이지 않는다.

/** '작은 창으로 열기'(StartPanel 의 helper-popup)와 다른 이름. 같으면 작은 창에서 눌렀을 때 자기 자신이 열림 */
const NAME = 'helper-popup-view'
const FEATURES = 'popup,width=400,height=720'

/** 빈 작은 창을 열고 이 창의 스타일을 옮겨 넣는다. 팝업이 막혀 있으면 null */
export function openPopoutWindow(): Window | null {
  const w = window.open('', NAME, FEATURES)
  if (!w) return null
  const d = w.document
  // 같은 이름의 창이 남아 있었으면 (원래 창을 새로 고친 뒤) 비우고 다시 쓴다
  d.head.replaceChildren()
  d.body.replaceChildren()
  d.title = 'Helper 팝업 화면'
  d.documentElement.lang = 'ko'
  d.documentElement.dataset.theme = 'light'
  for (const node of document.head.querySelectorAll('style, link[rel="stylesheet"]')) {
    if (node instanceof HTMLLinkElement) {
      const link = d.createElement('link')
      link.rel = 'stylesheet'
      link.href = node.href // 절대 주소 (빈 창에는 기준 주소가 없음)
      d.head.appendChild(link)
    } else {
      const style = d.createElement('style')
      style.textContent = node.textContent
      d.head.appendChild(style)
    }
  }
  w.focus()
  return w
}
