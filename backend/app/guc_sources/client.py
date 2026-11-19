"""
NTLM HTTP session for CMS and the student portal.

The GUC password lives only inside the HttpNtlmAuth object on this
session: never logged, never put in an exception message, never stored.
close() drops it. NTLM signs in per TCP connection, so the auth object
must stay alive while a collection runs (connections get reopened) --
that's why the password is held for the job's duration, not just for
the first request (see the design doc).

verify_portal() is the one sign-in attempt per connect: exactly one
request, no retry, so a wrong password can't lock the account.
"""

from urllib.parse import urlsplit

import requests
from requests_ntlm import HttpNtlmAuth

from .parsers import parse_redirect_token

PORTAL_BASE = "https://apps.guc.edu.eg/student_ext/"
CMS_BASE = "https://cms.guc.edu.eg/"

_REDIRECT_PAGE_MAX_CHARS = 2000
# The sign-in check must answer well inside the browser's 15 s request
# timeout, or the student is told nothing happened while it did.
VERIFY_TIMEOUT_SECONDS = 10.0


class GucAuthError(Exception):
    def __init__(self):
        super().__init__("GUC rejected the sign-in.")


class GucUnreachable(Exception):
    def __init__(self, reason: str = "GUC could not be reached."):
        super().__init__(reason)


def username_from_email(email: str) -> str:
    return (email or "").strip().split("@", 1)[0].lower()


class GucSession:

    def __init__(self, username: str, password: str, timeout: float = 30.0, http=None):
        self._auth = HttpNtlmAuth(f"GUC\\{username}", password)
        self._http = http if http is not None else requests.Session()
        self._http.auth = self._auth
        self._timeout = timeout
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def _request(self, method: str, url: str, timeout: float | None = None, **kwargs):
        if self._closed:
            raise GucUnreachable("The GUC session is closed.")
        try:
            response = self._http.request(method, url, timeout=timeout or self._timeout, **kwargs)
        except Exception:
            raise GucUnreachable() from None
        if response.status_code >= 400:
            status = response.status_code
            response.close()  # drop the response (and, through its hooks, the auth object) before raising
            if status == 401:
                raise GucAuthError()
            raise GucUnreachable(f"GUC answered {status} for {urlsplit(url).path}.")
        return response

    def verify_portal(self) -> None:
        self._request("GET", PORTAL_BASE + "index.aspx", timeout=VERIFY_TIMEOUT_SECONDS)

    def get(self, url: str) -> str:
        text = self._request("GET", url).text
        token = parse_redirect_token(text) if len(text) <= _REDIRECT_PAGE_MAX_CHARS else None
        if token:
            separator = "&" if "?" in url else "?"
            text = self._request("GET", f"{url}{separator}v={token}").text
        return text

    def post_form(self, url: str, fields: dict[str, str]) -> str:
        return self._request("POST", url, data=fields).text

    def download(self, url: str, max_bytes: int) -> bytes | None:
        response = self._request("GET", url, stream=True)
        chunks, size = [], 0
        try:
            for chunk in response.iter_content(65536):
                size += len(chunk)
                if size > max_bytes:
                    return None
                chunks.append(chunk)
        finally:
            response.close()
        return b"".join(chunks)

    def close(self) -> None:
        self._closed = True
        self._auth = None
        try:
            self._http.auth = None
            self._http.close()
        except Exception:
            pass
