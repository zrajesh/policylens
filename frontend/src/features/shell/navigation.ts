import {
  ClipboardCheck,
  CircleUser,
  FileText,
  GitCompareArrows,
  House,
  MessageCircleQuestion,
  ReceiptText,
  ShieldCheck,
  Wrench,
  type LucideIcon,
} from 'lucide-react'

// Destinations of the app shell (docs/UI_DESIGN.md sections 4.2 and 4.3).
export type NavItem = { label: string; to: string; icon: LucideIcon }

export const MAIN_NAV: readonly NavItem[] = [
  { label: 'Home', to: '/home', icon: House },
  { label: 'Policies', to: '/policies', icon: FileText },
]

export const CLAIM_TOOLS: readonly NavItem[] = [
  { label: 'Claim readiness', to: '/tools/claim', icon: ClipboardCheck },
  { label: 'Bill check', to: '/tools/bill', icon: ReceiptText },
  { label: 'Compare policies', to: '/tools/compare', icon: GitCompareArrows },
]

export const PRIVACY: NavItem = { label: 'Privacy', to: '/privacy', icon: ShieldCheck }

export const ASK: NavItem = { label: 'Ask', to: '/ask', icon: MessageCircleQuestion }

// Mobile bottom tab bar: each tab owns the paths that mark it current.
export type Tab = NavItem & { owns: readonly string[] }

export const TABS: readonly Tab[] = [
  { label: 'Home', to: '/home', icon: House, owns: ['/home'] },
  { label: 'Ask', to: '/ask', icon: MessageCircleQuestion, owns: ['/ask'] },
  { label: 'Policies', to: '/policies', icon: FileText, owns: ['/policies'] },
  { label: 'Tools', to: '/tools/claim', icon: Wrench, owns: ['/tools'] },
  { label: 'Me', to: '/settings', icon: CircleUser, owns: ['/settings', '/privacy'] },
]

/** True when `pathname` is `base` or below it (`/ask` owns `/ask/123`, not `/asking`). */
export function isWithin(pathname: string, base: string): boolean {
  return pathname === base || pathname.startsWith(`${base}/`)
}

export function isTabCurrent(pathname: string, tab: Tab): boolean {
  const { owns } = tab
  return owns.some((base) => isWithin(pathname, base))
}
