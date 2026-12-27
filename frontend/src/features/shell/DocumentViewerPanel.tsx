import { DockedViewer, useOptionalDocumentViewer } from '@/features/viewer/ViewerProvider'

/** Docked beside the conversation at 1440 px and wider (UI_DESIGN.md 4.1). Below that the viewer
 * opens as a slide-over or a bottom sheet when a citation is chosen (1.18). */
export default function DocumentViewerPanel() {
  const viewer = useOptionalDocumentViewer()
  const open = Boolean(viewer?.current && viewer.docked)
  return (
    <aside
      aria-label="Document viewer"
      className={`sticky top-16 hidden h-[calc(100dvh-4rem)] shrink-0 flex-col border-l border-border bg-surface xl:flex ${open ? 'w-[36rem]' : 'w-[28rem]'}`}
    >
      {open ? (
        <DockedViewer />
      ) : (
        <div className="p-6">
          <h2 className="text-h3 font-semibold">Document</h2>
          <p className="mt-2 text-small text-muted">Choose a citation in the answer to see the clause in your policy.</p>
        </div>
      )}
    </aside>
  )
}
