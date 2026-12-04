"""Follow redirects from explicitly configured short-link hosts."""

from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from urllib.parse import SplitResult, quote, urldefrag, urljoin

from .url_validation import identify_service, parse_short_link

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
MAX_REDIRECTS = 5
SOCKET_TIMEOUT_SECONDS = 5


def _redirect_location(url: SplitResult) -> str | None:
    connection_type = HTTPSConnection if url.scheme == "https" else HTTPConnection
    target = url.path or "/"
    if url.query:
        target += "?" + url.query
    target = quote(target, safe="/%?&=:@!$'()*+,;[]")

    with closing(connection_type(url.netloc, timeout=SOCKET_TIMEOUT_SECONDS)) as connection:
        connection.request("GET", target)
        with connection.getresponse() as response:
            if response.status in REDIRECT_STATUSES:
                return response.getheader("Location")
    return None


def resolve_short_link(url: str, allowed_hosts: tuple[str, ...]) -> str | None:
    """Return a supported media URL without requesting it during resolution."""
    visited: set[str] = set()
    try:
        for _ in range(MAX_REDIRECTS):
            request_url = urldefrag(url).url
            if request_url in visited:
                return None
            visited.add(request_url)

            parsed = parse_short_link(request_url, allowed_hosts)
            if parsed is None:
                return None
            location = _redirect_location(parsed)
            if not location:
                return None
            url = urljoin(url, location)
            if identify_service(url) is not None and not any(char.isspace() for char in url):
                return url
    except (HTTPException, OSError, ValueError):
        return None
    return None
