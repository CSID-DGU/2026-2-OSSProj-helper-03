// 관객 휴대폰 자막 화면 주소 (고정). 관객 화면은 접속 코드 없이 보기만 하므로 주소창의 쿼리(?code= 등)와 # 뒤는 모두 뺀다.

export function audienceUrl(loc: Pick<Location, 'origin' | 'pathname'> = window.location): string {
  return `${loc.origin}${loc.pathname}?view=audience`
}

/** 이 컴퓨터에서만 열리는 주소인지 (휴대폰으로 QR 을 찍어도 안 열림) */
export const onlyThisComputer = (loc: Pick<Location, 'hostname'> = window.location) =>
  ['localhost', '127.0.0.1', '[::1]'].includes(loc.hostname)
