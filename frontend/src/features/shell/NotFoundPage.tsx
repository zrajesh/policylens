import Page from './Page'
import PublicLayout from './PublicLayout'
import TextLink from './TextLink'

export default function NotFoundPage() {
  return (
    <PublicLayout>
      <Page title="Page not found" description="This address doesn't match any page. It may have moved, or the link may be mistyped.">
        <p>
          <TextLink to="/home">Go to Home</TextLink>
        </p>
      </Page>
    </PublicLayout>
  )
}
