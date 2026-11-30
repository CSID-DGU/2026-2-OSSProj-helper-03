import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { AudienceView } from './audience/AudienceView.tsx'

// ?view=audience 면 관객 휴대폰 자막 화면 (자막만), 아니면 오퍼레이터 보조 화면
const audience = new URLSearchParams(window.location.search).get('view') === 'audience'

createRoot(document.getElementById('root')!).render(<StrictMode>{audience ? <AudienceView /> : <App />}</StrictMode>)
