import { createRootRouteWithContext, createRoute, createRouter } from '@tanstack/react-router'
import type { QueryClient } from '@tanstack/react-query'
import AskPanel from '@/features/ask/AskPanel'
import UploadPanel from '@/features/ingest/UploadPanel'
import AppShell from '@/features/shell/AppShell'
import NotFoundPage from '@/features/shell/NotFoundPage'
import Page from '@/features/shell/Page'
import PublicLayout from '@/features/shell/PublicLayout'
import TextLink from '@/features/shell/TextLink'
import ToolsNav from '@/features/shell/ToolsNav'
import RootLayout from './RootLayout'

// Routes from docs/UI_DESIGN.md section 4.3. Screens not built yet show their heading and purpose;
// each screen's feature replaces its placeholder.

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
    component: () => <Page title="Set a new password" description="Open this page from the link in your reset email." />,
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/verify-email',
    component: () => <Page title="Verify your email" description="Open the link we emailed you to confirm your address." />,
  }),
  createRoute({
    getParentRoute: () => publicLayout,
    path: '/onboarding',
    component: () => (
      <Page title="Welcome to PolicyLens" description="Give your consent, add your first policy, and see its summary.">
        <p>
          <TextLink to="/home">Go to Home</TextLink>
        </p>
      </Page>
    ),
  }),
]

// Signed-in pages inside the app shell.
const appLayout = createRoute({ getParentRoute: () => rootRoute, id: 'app', component: AppShell })

const appRoutes = [
  createRoute({
    getParentRoute: () => appLayout,
    path: '/home',
    component: () => (
      <Page title="Home" description="Your policies and recent questions will appear here.">
        <p className="flex flex-wrap gap-x-6">
          <TextLink to="/policies">Add a policy</TextLink>
          <TextLink to="/ask">Ask a question</TextLink>
        </p>
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/policies',
    component: () => (
      <Page title="Your policies" description="Add your policy PDF and ask anything about it.">
        <UploadPanel />
      </Page>
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/policies/$policyId',
    component: () => (
      <Page title="Policy details" description="Overview, coverage, exclusions, waiting periods and documents for this policy." />
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/ask',
    component: () => (
      <Page title="Ask about your policy" description="Ask in plain words. Every answer shows the clause it comes from.">
        <AskPanel />
      </Page>
    ),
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
      <Page title="Privacy center" description="See what we keep, download your data, change how long we keep it, or delete everything." />
    ),
  }),
  createRoute({
    getParentRoute: () => appLayout,
    path: '/settings',
    component: () => <Page title="Settings" description="Profile, language, theme and notifications." />,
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
