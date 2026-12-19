import AskPanel from './features/ask/AskPanel'
import UploadPanel from './features/upload/UploadPanel'

export default function App() {
  return (
    <main className="container">
      <header>
        <h1>Production RAG</h1>
        <p className="muted">Upload PDFs, then ask questions grounded in their content.</p>
      </header>
      <UploadPanel />
      <AskPanel />
    </main>
  )
}
