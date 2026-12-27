import UploadPanel from '@/features/ingest/UploadPanel'
import Page from '@/features/shell/Page'
import PolicyLibrary from './PolicyLibrary'

/** /policies: add a policy, and the library with where each reading is (loaded on demand). */
export default function PoliciesScreen() {
  return (
    <Page title="Your policies" description="Add your policy PDF and ask anything about it.">
      <UploadPanel />
      <PolicyLibrary />
    </Page>
  )
}
