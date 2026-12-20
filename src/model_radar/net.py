"""HTTP fetching for public metadata APIs. GET only; no model files are ever downloaded."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "Mozilla/5.0 (compatible; model-radar/0.1; reporting-only)"
MAX_BYTES = 8_000_000
HERMES_DOTENV = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / ".env"
# Our own model servers: the only hosts the radar may read over plain http (read-only GET of /v1/models).
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class FetchError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status  # the HTTP status when the server answered with an error


CREDENTIAL_HEADERS = ("Authorization", "X-api-key")  # as urllib stores them (capitalised)


class SameHostCredentials(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but a key goes only to the origin it was meant for (scheme and host): a redirect to Hugging
    Face's file store, elsewhere, or to the same host over a different scheme or port drops it, as the requests
    library does (it compares origins). Our own servers are different again: their redirects are refused."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        origin = urllib.parse.urlsplit(req.full_url)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            target = urllib.parse.urlsplit(newurl)
            moved = (target.scheme, target.netloc) != (origin.scheme, origin.netloc)  # netloc carries any port
            if moved:
                for name in CREDENTIAL_HEADERS:
                    new.remove_header(name)
        return new


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Our own servers never need to redirect: a redirect comes back as its HTTP status, and a key is never sent on."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


open_following = urllib.request.build_opener(SameHostCredentials).open
open_local = urllib.request.build_opener(NoRedirects).open


def _hermes_get_secret():
    """Hermes's profile-scoped credential lookup (agent.secret_scope.get_secret, a public plugin surface), which
    honours the serving profile when one process serves several; None when the radar runs outside Hermes (the daily
    job as plain python)."""
    try:
        from agent.secret_scope import get_secret
    except ImportError:
        return None
    return get_secret


def secret_from_env(name, dotenv=None):
    """The value of `name`: inside Hermes through its profile-scoped secret lookup (which also covers the profile's
    .env); outside Hermes (a standalone daily run), from this process's environment, else from Hermes's .env file,
    where Hermes resolves a provider's `api_key: ${NAME}`. Returned to the caller only; never logged or stored."""
    get_secret = _hermes_get_secret()
    if get_secret is not None:
        return get_secret(name) or None
    value = os.environ.get(name)
    if value:
        return value
    try:
        lines = Path(dotenv or HERMES_DOTENV).read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        key, sep, raw = line.strip().removeprefix("export ").partition("=")
        if sep and key.strip() == name:
            return raw.strip().strip('"').strip("'") or None
    return None


def github_token_from_env():
    """Optional: raises GitHub's rate limit. GITHUB_TOKEN, else GH_TOKEN (through secret_from_env's scoping), else the
    logged-in gh CLI's token."""
    token = secret_from_env("GITHUB_TOKEN") or secret_from_env("GH_TOKEN")
    if token:
        return token
    try:
        r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


class Fetcher:
    def __init__(self, pause_s=0.2, timeout=30, github_token=None, opener=None, aa_key=None, local_hosts=None):
        self.pause_s = pause_s
        self.timeout = timeout
        self.github_token = github_token
        self.aa_key = aa_key
        # The machines' own model servers (from the settings), the only hosts the server check may call.
        self.local_hosts = set(local_hosts) if local_hosts is not None else set(LOCAL_HOSTS)
        self.opener = opener or open_following
        self.local_opener = opener or open_local
        self.calls = 0
        self.failures = 0

    def headers_for(self, url):
        headers = {"User-Agent": USER_AGENT}
        if url.startswith("https://api.github.com/"):
            headers["Accept"] = "application/vnd.github+json"
            if self.github_token:
                headers["Authorization"] = f"Bearer {self.github_token}"
        if url.startswith("https://artificialanalysis.ai/api/") and self.aa_key:
            headers["x-api-key"] = self.aa_key
        return headers

    def _get(self, url):
        if not url.startswith("https://"):
            raise FetchError(f"refusing non-https URL: {url}")
        last = None
        for attempt in range(2):
            if attempt:
                time.sleep(1.5 * attempt)  # a pause between the tries, never after the last one
            self.calls += 1
            try:
                req = urllib.request.Request(url, headers=self.headers_for(url), method="GET")
                with self.opener(req, timeout=self.timeout) as resp:
                    body = resp.read(MAX_BYTES + 1)
                if len(body) > MAX_BYTES:
                    raise FetchError(f"response too large from {url}")
                time.sleep(self.pause_s)
                return body
            except urllib.error.HTTPError as exc:
                last = FetchError(f"HTTP {exc.code} from {url.split('?')[0]}", status=exc.code)
                exc.close()  # an error answer is an open response: release its connection now
                if exc.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last = FetchError(f"network error from {url.split('?')[0]}: {exc}")
        self.failures += 1
        raise last

    def get_local_json(self, url, headers=None):
        """Read-only GET to one of our own model servers (plain http allowed only for these hosts). An error answer
        keeps its HTTP status, so a server that asks for a key is not mistaken for one that is down."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or parts.hostname not in self.local_hosts:
            raise FetchError(f"not one of our servers: {url}")
        self.calls += 1
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "model-radar/0.1 (reporting only)", **(headers or {})},
                                         method="GET")
            with self.local_opener(req, timeout=4) as resp:
                body = resp.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            self.failures += 1
            exc.close()  # an error answer is an open response: release its connection now
            if 300 <= exc.code < 400:
                raise FetchError(f"HTTP {exc.code} from {url}: it answered with a redirect, which the radar does not "
                                 "follow (a key is sent only to the server it belongs to)", status=exc.code) from exc
            raise FetchError(f"HTTP {exc.code} from {url}", status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self.failures += 1
            raise FetchError(f"no answer from {url}: {exc}") from exc
        if len(body) > MAX_BYTES:
            raise FetchError(f"response too large from {url}")
        return json.loads(body)

    def get_json(self, url):
        try:
            return json.loads(self._get(url))
        except json.JSONDecodeError as exc:
            raise FetchError(f"bad JSON from {url.split('?')[0]}") from exc

    def get_text(self, url):
        return self._get(url).decode("utf-8", errors="replace")
