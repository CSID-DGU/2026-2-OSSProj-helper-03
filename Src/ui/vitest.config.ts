import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// 시험(npm test)만 쓰는 설정. 빌드는 vite.config.ts 그대로
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    include: ['test/**/*.test.{ts,tsx}'],
    setupFiles: ['test/setup.ts'],
    restoreMocks: true,
    // 각자 컴퓨터의 .env.local (배포본 엔진 주소 등)이 시험에 끼지 않게 고정한다. 시험은 실제 서버에 붙지 않음 (test/fakeSocket.ts)
    env: { VITE_ENGINE_URL: 'ws://engine.test/ws', VITE_NEED_CODE: '', VITE_INPUTS: '' },
  },
})
