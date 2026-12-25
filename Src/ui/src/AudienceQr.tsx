// 관객 휴대폰 자막 화면 QR. 오퍼레이터가 공연 전 로비 화면에 띄우거나 이미지로 저장해 인쇄한다.
// 주소는 고정 (지금 보조 화면 주소 + ?view=audience). 관객 화면은 접속 코드 없이 보기만 하므로,
// 주소창에 붙어 있을 수 있는 접속 코드(?code=)는 QR 에 절대 넣지 않는다.
// 창이 떠 있는 동안에는 단축키 송출(Space, ↓, ↑, A, X)을 막고 Esc 로 창만 닫는다 (뒤에서 자막이 나가지 않게).

import { useEffect, useRef, useState } from 'react'
import QRCode from 'qrcode'
import { audienceUrl, onlyThisComputer } from './audienceLink'

export function AudienceQrButton({ className = 'ghost small' }: { className?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        type="button"
        className={className}
        onClick={() => setOpen(true)}
        title="관객이 휴대폰 카메라로 찍으면 자막만 보는 화면이 열리는 QR (접속 코드 없음)"
      >
        관객 QR
      </button>
      {open && <AudienceQrDialog onClose={() => setOpen(false)} />}
    </>
  )
}

function AudienceQrDialog({ onClose }: { onClose: () => void }) {
  const url = audienceUrl()
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    QRCode.toString(url, { type: 'svg', errorCorrectionLevel: 'M', margin: 2 })
      .then((svg) => {
        if (alive) setSrc(`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`)
      })
      .catch(() => {
        if (alive) setFailed(true)
      })
    return () => {
      alive = false
    }
  }, [url])

  // 창이 떠 있는 동안 단축키는 이 창이 먼저 받는다: Esc 는 창 닫기, 나머지 단축키 송출은 막음 (Tab 은 그대로).
  // 따로 띄운 팝업(popoutWindow.ts)에서 열었으면 그 창의 키만 받는다 (원래 창의 송출은 그대로 됨)
  const root = useRef<HTMLDivElement>(null)
  const openedIn = useRef<Window | null>(null)
  useEffect(() => {
    const win = root.current?.ownerDocument.defaultView ?? window
    openedIn.current ??= win
    // 따로 띄운 창이 닫혀 팝업 화면이 원래 창으로 돌아왔으면 같이 닫는다 (숨은 QR 이 원래 창의 단축키를 막지 않게)
    if (win !== openedIn.current) {
      onClose()
      return
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Tab') return
      e.stopImmediatePropagation()
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    win.addEventListener('keydown', onKey, true)
    return () => win.removeEventListener('keydown', onKey, true)
  }, [onClose])

  return (
    <div ref={root} className="qr-backdrop" role="dialog" aria-modal="true" aria-label="관객 자막 화면 QR" onClick={onClose}>
      <div className="qr-card" onClick={(e) => e.stopPropagation()}>
        <h2>관객 자막 화면</h2>
        {src ? (
          <img className="qr-img" src={src} alt={`관객 자막 화면 QR: ${url}`} />
        ) : (
          <p className="qr-wait">{failed ? 'QR 을 만들지 못했습니다. 아래 주소를 직접 알려 주세요' : 'QR 만드는 중'}</p>
        )}
        <p className="qr-url">{url}</p>
        {onlyThisComputer() && (
          <p className="qr-local">이 주소는 이 컴퓨터에서만 열려요. 휴대폰으로 보려면 인터넷에 올린 화면에서 QR 을 띄우세요</p>
        )}
        <p className="qr-note">
          휴대폰 카메라로 찍으면 접속 코드 없이 자막만 보는 화면이 열립니다. 송출한 줄만 나옵니다.
          <br />이 창이 떠 있는 동안에는 단축키 송출이 멈춥니다 (Esc 로 닫기).
        </p>
        <div className="qr-actions">
          {src && (
            <a className="qr-save" href={src} download="관객_QR.svg">
              이미지 저장
            </a>
          )}
          <button type="button" className="small" onClick={onClose}>
            닫기
          </button>
        </div>
      </div>
    </div>
  )
}
