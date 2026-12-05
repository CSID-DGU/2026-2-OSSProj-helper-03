// 관객 자막 글자를 줄마다 나눠 보여 준다 (원래 대사 아래 줄에 애드리브 대사가 붙어 올 때). 관객 화면 · 미리보기 공용.

export function SubtitleLines({ text }: { text: string }) {
  return (
    <>
      {text.split('\n').map((line, i) => (
        <span key={i} className="sub-line">
          {line}
        </span>
      ))}
    </>
  )
}
