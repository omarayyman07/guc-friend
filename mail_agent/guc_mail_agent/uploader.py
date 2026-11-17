"""HTTPS client for GUC Friend's two agent routes: GET /mail/ingest/ping and POST /mail/ingest."""

import httpx


class UploadError(RuntimeError):
    """Temporary problem (network, 5xx, rate limit). Retry next cycle."""


class TokenRevoked(UploadError):
    """401: the ingest token is invalid or was revoked. Stop until setup issues a new one."""


class NotAllowed(UploadError):
    """403: inbox sync isn't enabled for this GUC Friend account."""


class UploadRejected(UploadError):
    """422/413: the server refused this payload. Not worth retrying as-is."""


class Uploader:

    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None, timeout: float = 30.0):
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client or httpx.Client(timeout=timeout)

    def _check(self, response: httpx.Response) -> None:

        if response.status_code == 401:
            raise TokenRevoked()
        if response.status_code == 403:
            raise NotAllowed()
        if response.status_code in (413, 422):
            raise UploadRejected(str(response.status_code))
        if response.status_code >= 400:
            raise UploadError(str(response.status_code))

    def ping(self) -> bool:
        try:
            response = self._client.get(f"{self._base_url}/mail/ingest/ping", headers=self._headers)
        except httpx.HTTPError as error:
            raise UploadError(type(error).__name__) from None
        self._check(response)
        return True

    def upload(self, emails: list[dict]) -> dict:
        try:
            response = self._client.post(
                f"{self._base_url}/mail/ingest", json={"emails": emails}, headers=self._headers
            )
        except httpx.HTTPError as error:
            raise UploadError(type(error).__name__) from None
        self._check(response)
        return response.json()
