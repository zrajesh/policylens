import { createRootRouteWithContext, createRoute, createRouter, lazyRouteComponent, redirect } from '@tanstack/react-router'
import type { QueryClient } from '@tanstack/react-query'
import { MAX_QUESTION_LENGTH } from '@/features/ask/api'
import { asPolicyTab } from '@/features/policy/policyTabs'
import PrivacyNotice from '@/features/session/PrivacyNotice'
import YourData from '@/features/session/YourData'
import AppShell from '@/features/shell/AppShell'
import NotFoundPage from '@/features/shell/NotFoundPage'
import Page from '@/features/shell/Page'
import PublicLayout from '@/features/shell/PublicLayout'
import TextLink from '@/features/shell/TextLink'
import ToolsNav from '@/features/shell/ToolsNav'
import RootLayout from './RootLayout'

// Routes from docs/UI_DESIGN.md section 4.3. Screens not built yet show their heading and purpose;
// each screen's feature replaces its placeholder.
//
// MVP (feature 1.0, docs/decisions/0006): there are no accounts. `/` and the account pages (sign-in,
// sign-up, password reset, email verification, onboarding) lead straight to Home. Their definitions
// stay so v2 can restore them by removing `toHome`.
const toHome = () => {
  throw redirect({ to: '/home', replace: true })
}

type RouterContext = { queryClient: QueryClient }


const rootRoute = createRootRouteWithContext<RouterContext>()({
  component: RootLayout,
  notFoundComponent: NotFoundPage,
})

// Public pages: no app navigation.
const publicLayout = createRoute({ getParentRoute: () => rootRoute, id: 'public', component: PublicLayout })

const publicRoutes = [
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/',
    beforeLoad: toHome,
    component: () => (
      <Page title="Understand your health policy" description="Add your policy PDF and ask anything about it. Every answer shows the clause it comes from.">
        <p className="flex flex-wrap gap-x-6">
          <TextLink to="/signup">Create an account</TextLink>
          <TextLink to="/login">Sign in</TextLink>
        </p>
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/login',
    beforeLoad: toHome,
    component: () => (
      <Page title="Sign in" description="Sign in with your email and password, or continue with Google.">
        <p className="flex flex-wrap gap-x-6">
          <TextLink to="/forgot-password">Forgot password?</TextLink>
          <TextLink to="/signup">Create an account</TextLink>
        </p>
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/signup',
    beforeLoad: toHome,
    component: () => (
      <Page title="Create your account" description="Create an account to keep your policies and answers in one place.">
        <p>
          <TextLink to="/login">Already have an account? Sign in</TextLink>
        </p>
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/forgot-password',
    beforeLoad: toHome,
    component: () => (
      <Page title="Reset your password" description="We'll email you a link to set a new password.">
        <p>
          <TextLink to="/login">Back to sign in</TextLink>
        </p>
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/reset-password',
    beforeLoad: toHome,
    component: () => <Page title="Set a new password" description="Open this page from the link in your reset email." />,
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/verify-email',
    beforeLoad: toHome,
    component: () => <Page title="Verify your email" description="Open the link we emailed you to confirm your address." />,
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/onboarding',
    beforeLoad: toHome,
    component: () => (
      <Page title="Welcome to PolicyLens" description="Give your consent, add your first policy, and see its summary.">
        <p>
          <TextLink to="/home">Go to Home</TextLink>
        </p>
      </Page>
    ),
  }),
]

// App pages inside the app shell; an anonymous session is all they need.
const appLayout = createRoute({ getParentRoute: () => rootRoute, id: 'app', component: AppShell })

const appRoutes = [
  createRoute({
    getParentRoute: () => appLayout,
    path: '/home',
    // Screens with real content load on demand (1.14), keeping the first app route within its budget.
    component: lazyRouteComponent(() => import('@/features/home/HomeScreen')),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/policies',
    component: lazyRouteComponent(() => import('@/features/library/PoliciesScreen')),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/policies/$policyId',
    validateSearch: (search: Record<string, unknown>): { tab?: string } => ({ tab: asPolicyTab(search.tab) }),
    component: lazyRouteComponent(() => import('@/features/policy/PolicyDetailRoute')),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/ask',
    // From the Home Ask bar: the question, and the policy it's about (used by the Ask screen, 1.17).
    validateSearch: (search: Record<string, unknown>): { q?: string; policy?: string } => {
      const { q, policy } = search
      return {
        q: typeof q === 'string' && q.trim() ? q.slice(0, MAX_QUESTION_LENGTH) : undefined,
        policy: typeof policy === 'string' && policy ? policy : undefined,
      }
    },
    component: lazyRouteComponent(() => import('@/features/ask/AskScreen')),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/ask/$conversationId',
    component: () => <Page title="Conversation" description="Your questions and answers about this policy." />,
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/tools/claim',
    component: () => (
      <Page title="Claim readiness check" description="Check whether your claim has what your insurer asks for, before you file it.">
        <ToolsNav />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/tools/bill',
    component: () => (
      <Page title="Bill check" description="Compare a hospital bill with what your policy covers.">
        <ToolsNav />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/tools/compare',
    component: () => (
      <Page title="Compare policies" description="See two policies side by side: cover, limits, exclusions and waiting periods.">
        <ToolsNav />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/privacy',
    component: () => (
      <Page title="Privacy center" description="See what we keep, how long we keep it, and delete everything.">
        <PrivacyNotice />
        <YourData />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/settings',
    component: () => (
      <Page title="Settings" description="Theme, language and your data.">
        <PrivacyNotice />
        <YourData />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/admin',
    component: () => <Page title="Ops console" description="Internal tools for the PolicyLens team. Only staff accounts can use them." />,
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/admin/$',
    component: () => <Page title="Ops console" description="Internal tools for the PolicyLens team. Only staff accounts can use them." />,
  }),
]

const routeTree = rootRoute.addChildren([publicLayout.addChildren(publicRoutes), appLayout.addChildren(appRoutes)])

export function createAppRouter(queryClient: QueryClient) {
  return createRouter({
    routeTree,
    context: { queryClient },
    defaultPreload: 'intent',
    defaultPreloadStaleTime: 0,
    scrollRestoration: true,
  })
}

declare module '@tanstack/react-router' {
  interface Register {
    router: ReturnType<typeof createAppRouter>
  }
}
