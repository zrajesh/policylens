import AskPanel from './features/ask/AskPanel'
import UploadPanel from './features/upload/UploadPanel'

export default function App() {
  return (
    <main className="container">
      <header>
        <h1>PolicyLens</h1>
        <p className="muted">Upload your health insurance policy and ask anything about it.</p>
      </header>
      <UploadPanel />
      <AskPanel />
    </main>
  )
}
