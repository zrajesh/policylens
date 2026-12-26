/** Docked beside the conversation at 1440 px and wider (UI_DESIGN.md 4.1). Below that the viewer
 * opens as a slide-over or sheet when a citation is chosen (1.18). */
export default function DocumentViewerPanel() {
  return (
    <aside
      aria-label="Document viewer"
      className="sticky top-16 hidden h-[calc(100dvh-4rem)] w-[28rem] shrink-0 border-l border-border bg-surface p-6 xl:block"
    >
      <h2 className="text-h3 font-semibold">Document</h2>
      <p className="mt-2 text-small text-muted">Choose a citation in the answer to see the clause in your policy.</p>
    </aside>
  )
}
