"""Fetch small, public HTTP(S) pages pasted into a mentor message, with SSRF protections."""
from html.parser import HTMLParser
import ipaddress
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BYTES = 1_000_000
MAX_CHARS = 12000


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, _attrs):
        if tag.lower() in {"script", "style", "noscript", "svg"}: self.hidden += 1
        elif tag.lower() in {"p", "br", "div", "li", "h1", "h2", "h3", "tr"}: self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript", "svg"} and self.hidden: self.hidden -= 1
        elif tag.lower() in {"p", "div", "li", "h1", "h2", "h3", "tr"}: self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden and data.strip(): self.parts.append(data.strip())


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validate(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only public HTTP or HTTPS links can be read.")
    if parsed.port not in (None, 80, 443):
        raise ValueError("Links on custom ports cannot be read.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("Private network links cannot be read.")
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
        except OSError as error:
            raise ValueError("The link host could not be reached.") from error
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Private network links cannot be read.")
    return parsed


def fetch_public_page(url):
    """Return a bounded text snapshot. Errors become status labels instead of failing the chat."""
    opener = build_opener(_NoRedirect)
    current = url
    for _ in range(4):
        parsed = _validate(current)
        request = Request(current, headers={"User-Agent": "AcademicProjectMentor/1.0", "Accept": "text/html,text/plain,application/pdf", "Accept-Encoding": "identity"})
        try:
            response = opener.open(request, timeout=8)
        except HTTPError as error:
            if error.code in {301, 302, 303, 307, 308}:
                location = error.headers.get("Location")
                if not location: return {"url": current, "status": "unavailable", "content": ""}
                next_url = urljoin(current, location)
                if parsed.scheme == "https" and urlsplit(next_url).scheme != "https":
                    return {"url": current, "status": "blocked redirect", "content": ""}
                current = next_url
                continue
            return {"url": current, "status": f"HTTP {error.code}", "content": ""}
        except (URLError, TimeoutError, OSError):
            return {"url": current, "status": "unavailable", "content": ""}
        with response:
            mime = response.headers.get_content_type().lower()
            if mime not in {"text/html", "text/plain", "application/pdf"}:
                return {"url": current, "status": "unsupported page format", "content": ""}
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES: return {"url": current, "status": "page too large", "content": ""}
        if mime == "application/pdf":
            from .file_extraction import extract_text
            content, status = extract_text("linked-page.pdf", data)
            return {"url": current, "status": "ready" if status == "ready" else "unreadable PDF", "content": content[:MAX_CHARS]}
        text = data.decode("utf-8", errors="replace")
        if mime == "text/html":
            parser = _Text()
            try: parser.feed(text)
            except Exception: pass
            text = "\n".join(line.strip() for line in " ".join(parser.parts).splitlines() if line.strip())
        return {"url": current, "status": "ready", "content": text[:MAX_CHARS]}
    return {"url": current, "status": "too many redirects", "content": ""}
