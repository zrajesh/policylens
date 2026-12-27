// pdf.js, loaded only with the viewer chunk. It parses and renders in its own web worker.
import { getDocument, GlobalWorkerOptions, TextLayer, type PDFDocumentProxy } from 'pdfjs-dist'
// oxlint-disable-next-line import/default -- Vite's ?url import gives the worker file's URL
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

GlobalWorkerOptions.workerSrc = workerUrl

export { TextLayer }
export type { PDFDocumentProxy }
export type { PDFPageProxy, PageViewport } from 'pdfjs-dist'

/** Reads the whole file in one request: the signed link is short-lived, so no range requests later. */
export async function loadPdf(url: string, signal?: AbortSignal): Promise<PDFDocumentProxy> {
  const task = getDocument({
    url,
    disableRange: true,
    disableStream: true,
    disableAutoFetch: true,
    withCredentials: false,
  })
  const abort = () => void task.destroy()
  signal?.addEventListener('abort', abort, { once: true })
  try {
    return await task.promise
  } finally {
    signal?.removeEventListener('abort', abort)
  }
}

/** The page's text items as the text layer draws them, one string per span. */
export async function pageItems(pdf: PDFDocumentProxy, page: number): Promise<string[]> {
  const content = await (await pdf.getPage(page)).getTextContent()
  return content.items.flatMap((item) => ('str' in item ? [item.str] : []))
}
