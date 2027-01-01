"""HTTP fetching for public metadata APIs. GET only; no model files are ever downloaded."""
import contextlib
import ipaddress
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from contextvars import ContextVar

USER_AGENT = "Mozilla/5.0 (compatible; model-radar/0.1; reporting-only)"
MAX_BYTES = 8_000_000
# Our own model servers: the only hosts the radar may read over plain http (read-only GET of /v1/models).
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def is_loopback(host):
    """True for this machine only: localhost, 127.0.0.0/8 and ::1 (a name like 127.0.0.1.example is not)."""
    if not host:
        return False
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def server_url_problem(url):
    """Why a model server's address is refused, or None: http(s) only, no user name or password in it (a key is
    named by its variable instead), and plain http only for a server on this machine, so a key never crosses a
    network in clear text."""
    try:
        parts = urllib.parse.urlsplit(str(url))
        host = parts.hostname
    except ValueError:
        return "is not a valid address"
    if parts.scheme not in ("http", "https") or not host:
        return "must be an http(s) address that ends in /v1/models (the list of models it serves)"
    if "@" in parts.netloc:
        return "must not carry a user name or password: give the key's variable name in key_env instead"
    if parts.scheme == "http" and not is_loopback(host):
        return ("plain http is allowed only for a server on this machine (127.0.0.1, localhost, ::1): use https "
                "for a server on another machine")
    return None


def web_url(url):
    """An outside link the page may show: the address itself when it is http(s) with a host and no user name or
    password, else None (javascript:, data:, relative and malformed links never reach the page)."""
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or any(ord(c) < 33 or ord(c) == 127 for c in url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or "@" in parts.netloc:
        return None
    return url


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


_secret_lookup = ContextVar("model_radar_secret_lookup", default=None)


@contextlib.contextmanager
def secrets_from(lookup):
    """Read credentials with `lookup(name)` for the calls inside: Hermes's profile-scoped lookup."""
    token = _secret_lookup.set(lookup)
    try:
        yield
    finally:
        _secret_lookup.reset(token)


def secret_from_env(name):
    """The value of the credential named `name`, only through Hermes's routes (catalog rule 11): inside Hermes,
    the profile-scoped lookup the caller set with `secrets_from`, which also covers the profile's own .env and never
    hands one profile another's key; outside Hermes (the daily job run as plain python), the variables that run was
    started with. Never read from a file here; returned to the caller only, never logged or stored."""
    lookup = _secret_lookup.get()
    if lookup is not None:
        return lookup(name) or None
    return os.environ.get(name) or None


def github_token_from_env():
    """Optional: GITHUB_TOKEN (else GH_TOKEN) raises GitHub's anonymous rate limit."""
    return secret_from_env("GITHUB_TOKEN") or secret_from_env("GH_TOKEN")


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
        problem = server_url_problem(url)
        if problem:
            raise FetchError(f"refused server address: {problem}")
        parts = urllib.parse.urlsplit(url)
        if parts.hostname not in self.local_hosts:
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
