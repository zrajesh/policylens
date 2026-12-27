import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { createMemoryHistory, createRootRoute, createRoute, createRouter, Outlet, RouterProvider } from '@tanstack/react-router'
import { render, screen } from '@testing-library/react'
import type { ReactElement } from 'react'
import { testQueryClient } from './render'

// The app's paths a screen links or navigates to; each shows a heading naming it.
const OTHER_PATHS = ['/home', '/policies', '/policies/$policyId', '/ask']

/** Renders `Screen` at `pattern` inside a real router (memory history) at `url`, with a fresh query
 * client, so links, search params and navigation behave as in the app. */
export async function renderRoute(Screen: () => ReactElement, { pattern, url, client = testQueryClient() }: { pattern: string; url: string; client?: QueryClient }) {
  const rootRoute = createRootRoute({ component: Outlet })
  const routes = [pattern, ...OTHER_PATHS.filter((path) => path !== pattern)].map((path) =>
    createRoute({
      getParentRoute: () => rootRoute,
      path,
      component: path === pattern ? Screen : () => <h1>Route {path}</h1>,
    }),
  )
  const router = createRouter({ routeTree: rootRoute.addChildren(routes), history: createMemoryHistory({ initialEntries: [url] }) })
  const utils = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  await screen.findByText((_, element) => element === document.body)
  return { ...utils, router, client }
}
