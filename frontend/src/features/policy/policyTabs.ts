// The policy detail tabs (UI_DESIGN.md 5.5), in order; the URL's ?tab= names one (overview is the default).
export const POLICY_TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'coverage', label: 'Coverage' },
  { id: 'exclusions', label: 'Exclusions' },
  { id: 'waiting', label: 'Waiting periods' },
  { id: 'documents', label: 'Documents' },
] as const
export type PolicyTab = (typeof POLICY_TABS)[number]['id']

export function asPolicyTab(value: unknown): PolicyTab | undefined {
  return POLICY_TABS.find(({ id }) => id === value)?.id
}
