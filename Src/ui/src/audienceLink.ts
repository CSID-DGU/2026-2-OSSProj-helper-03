// 관객 휴대폰 자막 화면 주소 (고정). 관객 화면은 접속 코드 없이 보기만 하므로 주소창의 쿼리(?code= 등)와 # 뒤는 모두 뺀다.

export function audienceUrl(loc: Pick<Location, 'origin' | 'pathname'> = window.location): string {
  return `${loc.origin}${loc.pathname}?view=audience`
}
