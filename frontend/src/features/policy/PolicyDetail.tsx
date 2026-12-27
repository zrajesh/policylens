import { useQuery } from '@tanstack/react-query'
import { useNavigate, useSearch } from '@tanstack/react-router'
import { useState } from 'react'
import { LibraryError, Refreshing } from '@/features/library/LibraryStates'
import Page from '@/features/shell/Page'
import TextLink from '@/features/shell/TextLink'
import { isNotFound, policyQuery, type Policy } from './api'
import PolicyDocuments from './PolicyDocuments'
import PolicyHeader from './PolicyHeader'
import { Coverage, Exclusions, Overview, WaitingPeriods } from './sections'
import SummarySurface from './SummarySurface'
import Tabs from './Tabs'
import { asPolicyTab, POLICY_TABS, type PolicyTab } from './policyTabs'
import useReadingUpdates from './useReadingUpdates'

function HeaderSkeleton() {
  return (
    <div>
      <p className="sr-only">Loading the policy…</p>
      <div aria-hidden="true" className="flex flex-col gap-3">
        <span className="skeleton h-9 w-2/3 max-w-md rounded-sm" />
        <span className="skeleton h-5 w-1/2 max-w-sm rounded-sm" />
        <span className="skeleton mt-4 h-11 w-full max-w-xl rounded-sm" />
      </div>
    </div>
  )
}

/** Policy detail (UI_DESIGN.md 5.5): header, then tabs over the summary card and the documents. */
export default function PolicyDetail({ policyId }: { policyId: string }) {
  const { data: policy, error, isPending, isFetching, refetch } = useQuery(policyQuery(policyId))
  const documents = useReadingUpdates()

  if (policy === undefined && isNotFound(error))
    return (
      <Page title="We couldn't find this policy" description="It may have been deleted, or the link is wrong. Only you can see your policies.">
        <p>
          <TextLink to="/policies">Go to your policies</TextLink>
        </p>
      </Page>
    )
  if (policy === undefined && error)
    return (
      <Page title="Policy details">
        <LibraryError error={error} onRetry={() => void refetch()} />
      </Page>
    )
  if (isPending || policy === undefined) return <HeaderSkeleton />

  return (
    <div className="flex flex-col gap-6">
      <div className="h-0.5">{isFetching ? <Refreshing label="Updating the policy" /> : null}</div>
      {error ? <LibraryError error={error} onRetry={() => void refetch()} /> : null}
      <PolicyHeader policy={policy} />
      <PolicySections policy={policy} documents={documents} />
    </div>
  )
}

function PolicySections({ policy, documents }: { policy: Policy; documents: ReturnType<typeof useReadingUpdates> }) {
  const { id, status } = policy
  const search = useSearch({ strict: false })
  const navigate = useNavigate()
  const { tab } = search as { tab?: unknown }
  const selected = asPolicyTab(tab) ?? 'overview'
  const [today] = useState(() => new Date())

  function select(next: PolicyTab) {
    void navigate({ to: '.', search: { tab: next === 'overview' ? undefined : next }, replace: true, resetScroll: false })
  }

  return (
    <Tabs label="Policy sections" tabs={POLICY_TABS} selected={selected} onSelect={select}>
      {selected === 'documents' ? (
        <PolicyDocuments policyId={id} documents={documents} />
      ) : (
        <section aria-labelledby="summary-heading">
          <h2 id="summary-heading" className={selected === 'overview' ? 'mb-3 text-h3 font-semibold' : 'sr-only'}>
            Summary
          </h2>
          <SummarySurface policyId={id} status={status}>
            {(fields) => {
              if (selected === 'coverage') return <Coverage fields={fields} />
              if (selected === 'exclusions') return <Exclusions fields={fields} />
              if (selected === 'waiting') return <WaitingPeriods fields={fields} today={today} />
              return <Overview fields={fields} />
            }}
          </SummarySurface>
        </section>
      )}
    </Tabs>
  )
}
