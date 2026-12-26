import { useEffect, type ReactNode } from 'react'

type PageProps = { title: string; description?: string; children?: ReactNode }

/** A screen's main heading and browser title. The heading takes focus after navigation (useRouteFocus). */
export default function Page({ title, description = '', children }: PageProps) {
  useEffect(() => {
    document.title = `${title} · PolicyLens`
  }, [title])

  return (
    <>
      <h1 tabIndex={-1} className="text-h1 font-[650] focus:shadow-none focus:outline-none">
        {title}
      </h1>
      {description ? <p className="mt-2 text-muted">{description}</p> : null}
      {children ? <div className="mt-6 flex flex-col gap-5">{children}</div> : null}
    </>
  )
}
