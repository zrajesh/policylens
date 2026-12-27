/** A page-shaped skeleton in the viewer's final layout, while the document loads. */
export function PageSkeleton() {
  return (
    <output aria-label="Loading document" className="block flex-1 overflow-hidden p-4">
      <div className="mx-auto aspect-[612/792] w-full max-w-xl rounded-md border border-border bg-surface-raised p-6">
        <span className="skeleton h-4 w-2/3 rounded-sm" />
        <span className="skeleton mt-4 h-3 w-full rounded-sm" />
        <span className="skeleton mt-2 h-3 w-5/6 rounded-sm" />
        <span className="skeleton mt-2 h-3 w-4/5 rounded-sm" />
      </div>
    </output>
  )
}

/** The viewer while its code loads: the toolbar's shape, then a page. */
export default function ViewerSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-14 shrink-0 items-center gap-3 border-b border-border px-4">
        <span className="skeleton h-4 w-40 rounded-sm" />
        <span className="skeleton ml-auto h-8 w-24 rounded-md" />
      </div>
      <PageSkeleton />
    </div>
  )
}
