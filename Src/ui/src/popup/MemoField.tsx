// 보낸 애드리브의 메모 칸 (Enter 나 칸을 벗어나면 저장). 저장은 adlibLog.ts

import { useState } from 'react'

export function MemoField({ initial, onSave }: { initial: string; onSave: (memo: string) => void }) {
  const [draft, setDraft] = useState(initial)
  const [saved, setSaved] = useState(initial !== '')
  const save = () => {
    if (draft.trim() === initial.trim() && saved) return
    onSave(draft.trim())
    setSaved(draft.trim() !== '')
  }
  return (
    <div className="pp-memo">
      <input
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value)
          setSaved(false)
        }}
        onBlur={save}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
            e.preventDefault()
            save()
            e.currentTarget.blur()
          }
        }}
        placeholder="메모 (예: 관객이 웃음)"
        aria-label="애드리브 메모"
      />
      {saved && <span className="pp-memo-ok">저장됨</span>}
    </div>
  )
}
