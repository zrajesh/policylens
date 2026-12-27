import { useParams } from '@tanstack/react-router'
import PolicyDetail from './PolicyDetail'

/** The /policies/$policyId screen, loaded on demand. Keyed by id so another policy starts fresh. */
export default function PolicyDetailRoute() {
  const { policyId = '' } = useParams({ strict: false })
  return <PolicyDetail key={policyId} policyId={policyId} />
}
