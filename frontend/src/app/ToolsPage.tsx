import AskPanel from '@/features/ask/AskPanel'
import UploadPanel from '@/features/ingest/UploadPanel'

export default function ToolsPage() {
  return (
    <>
      <h1 className="text-h1 font-semibold">Understand your health policy</h1>
      <p className="mt-2 text-muted">Add your policy PDF and ask anything about it.</p>
      <div className="mt-6 flex flex-col gap-5">
        <UploadPanel />
        <AskPanel />
      </div>
    </>
  )
}
