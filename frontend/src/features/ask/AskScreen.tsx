import { useSearch } from '@tanstack/react-router'
import Page from '@/features/shell/Page'
import AskPanel from './AskPanel'

/** /ask (loaded on demand). A question from the Home Ask bar arrives as ?q= and is filled in. */
export default function AskScreen() {
  const { q = '' } = useSearch({ strict: false }) as { q?: string }
  return (
    <Page title="Ask about your policy" description="Ask in plain words. Every answer shows the clause it comes from.">
      <AskPanel initialQuestion={q} />
    </Page>
  )
}
