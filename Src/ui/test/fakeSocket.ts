// 가짜 엔진 연결. 화면이 연 연결과 보낸 메시지를 모으고, 시험이 엔진 대신 열고 · 보내고 · 끊는다

import { act } from '@testing-library/react'
import type { ClientMessage, ServerMessage } from '../src/protocol'

export class FakeSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  /** 이번 시험에서 화면이 연 연결 전부 (오래된 것부터) */
  static all: FakeSocket[] = []
  static get last(): FakeSocket {
    const ws = FakeSocket.all.at(-1)
    if (!ws) throw new Error('화면이 연결을 열지 않았음')
    return ws
  }

  readonly url: string
  readyState: number = FakeSocket.CONNECTING
  binaryType = 'blob'
  /** 화면이 보낸 것 (글자 메시지는 풀어서, 소리 조각은 그대로) */
  sent: (ClientMessage | ArrayBuffer)[] = []
  /** 연결이 열리자마자 하는 인사(link.hello)를 한 횟수. 회차와 상관없어서 sent 에는 넣지 않는다 */
  hellos = 0
  /** 인사에 넣은 화면 번호 (client_id) */
  greetedAs: string | undefined
  onopen: (() => void) | null = null
  onmessage: ((e: { data: unknown }) => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null

  constructor(url: string) {
    this.url = url
    FakeSocket.all.push(this)
  }

  send(data: string | ArrayBuffer) {
    if (this.readyState !== FakeSocket.OPEN) throw new Error('열리지 않은 연결로 보냄')
    const msg = typeof data === 'string' ? (JSON.parse(data) as ClientMessage) : data
    if (!(msg instanceof ArrayBuffer) && msg.type === 'link.hello') {
      this.hellos++
      this.greetedAs = msg.client_id
    } else this.sent.push(msg)
  }

  /** 화면이 닫음 */
  close() {
    this.shut(1000)
  }

  /** 엔진: 연결이 열림 */
  open() {
    act(() => {
      this.readyState = FakeSocket.OPEN
      this.onopen?.()
    })
  }

  /** 엔진: 메시지를 보냄 */
  emit(...msgs: ServerMessage[]) {
    act(() => msgs.forEach((m) => this.onmessage?.({ data: JSON.stringify(m) })))
  }

  /** 엔진: 글자 그대로 보냄 (깨진 메시지) */
  emitRaw(data: string) {
    act(() => this.onmessage?.({ data }))
  }

  /** 엔진 쪽에서 끊김 */
  drop(code = 1006) {
    act(() => this.shut(code))
  }

  /** 보낸 메시지 중 이 종류만 */
  sentOf<T extends ClientMessage['type']>(type: T) {
    return this.sent.filter((m): m is Extract<ClientMessage, { type: T }> => !(m instanceof ArrayBuffer) && m.type === type)
  }

  private shut(code: number) {
    if (this.readyState === FakeSocket.CLOSED) return
    this.readyState = FakeSocket.CLOSED
    this.onclose?.({ code })
  }
}
