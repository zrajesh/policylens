// A document with a folded corner whose fold forms a lens (UI_DESIGN.md 2). Monochrome, 16 px safe.
export default function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-hidden="true" className="shrink-0 text-primary">
      <path d="M7 3h12l7 7v19H7z" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" />
      <path d="M19 3v7h7" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" />
      <circle cx="15" cy="19" r="4.5" stroke="currentColor" strokeWidth="2.4" />
      <path d="m18.5 22.5 3 3" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
    </svg>
  )
}
