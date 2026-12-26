"""Google sign-in (OAuth 2.0 authorization code with PKCE, OpenID Connect userinfo), and a simulator."""

import base64
import binascii
from urllib.parse import urlencode

import httpx

from policylens.adapters.providers._http import client, digest, json_body, malformed
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.errors import InvalidInput
from policylens.domain.models import OAuthIdentity

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (an endpoint, not a secret)
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SIMULATED_EMAIL = "sim.user@example.com"
_SIM_PREFIX = "sim."


class GoogleOAuth:
    provider = "google"
    request_path = True

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._retry = retry
        self._transport = transport

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    def authorization_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        query = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    async def exchange_code(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthIdentity:
        form = {
            "code": code,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
        # Token and userinfo are one sign-in: they share a single request-path budget.
        until = self._retry.deadline()
        async with client(self._transport, self.policy.timeout_s) as http:

            async def token() -> str:
                data = json_body(check_status(await http.post(TOKEN_URL, data=form)))
                if not isinstance(data, dict) or not data.get("access_token"):
                    raise malformed("access_token")
                return str(data["access_token"])

            access_token = await self._retry.call("oauth.token", token, deadline_at=until)

            async def userinfo() -> OAuthIdentity:
                response = await http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
                data = json_body(check_status(response))
                try:
                    return OAuthIdentity(
                        subject=str(data["sub"]),
                        email=str(data["email"]),
                        email_verified=data.get("email_verified") is True,
                        name=data.get("name"),
                    )
                except (KeyError, TypeError) as exc:
                    raise malformed("sub, email") from exc

            return await self._retry.call("oauth.userinfo", userinfo, deadline_at=until)


class SimulatedOAuth:
    """The consent step is skipped: the authorization URL sends the browser straight back to the
    redirect URI with a code naming a synthetic account. Refused in production (see registry)."""

    provider = "simulator"
    request_path = True

    def __init__(self, retry: Retry) -> None:
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    @staticmethod
    def simulator_code(email: str) -> str:
        return _SIM_PREFIX + base64.urlsafe_b64encode(email.encode()).decode().rstrip("=")

    def authorization_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        sep = "&" if "?" in redirect_uri else "?"
        return f"{redirect_uri}{sep}{urlencode({'code': self.simulator_code(SIMULATED_EMAIL), 'state': state})}"

    async def exchange_code(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthIdentity:
        if not code.startswith(_SIM_PREFIX):
            raise InvalidInput("Invalid authorization code")
        raw = code.removeprefix(_SIM_PREFIX)
        try:
            email = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise InvalidInput("Invalid authorization code") from exc
        if "@" not in email:
            raise InvalidInput("Invalid authorization code")
        return OAuthIdentity(
            subject=f"sim-{digest(email.lower())[:21]}",
            email=email,
            email_verified=True,
            name=email.split("@", 1)[0],
        )
