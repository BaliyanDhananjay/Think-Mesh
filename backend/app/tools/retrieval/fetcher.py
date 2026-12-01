import asyncio
import hashlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from urllib.parse import urljoin

import httpx
from protego import Protego

from app.config import Settings
from app.schemas.sources import RetrievedDocument
from app.tools.retrieval.extractor import extract_document
from app.tools.retrieval.normalizer import normalize_url
from app.utils.exceptions import RetrievalError

USER_AGENT = "ThinkMeshResearch/0.1"
REDIRECTS = {301, 302, 303, 307, 308}
ROBOTS_MAX_BYTES = 512_000
Resolver = Callable[[str, int], Awaitable[list[str]]]


def _location(base: str, location: str) -> str:
    try:
        return normalize_url(urljoin(base, location))
    except (ValueError, httpx.InvalidURL):
        raise RetrievalError("invalid_redirect", "blocked") from None


async def resolve_host(host: str, port: int) -> list[str]:
    records = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(record[4][0] for record in records))


def validate_public_address(value: str) -> None:
    address = ipaddress.ip_address(value)
    if (
        not address.is_global
        or address.is_multicast
        or (
            isinstance(address, ipaddress.IPv6Address)
            and (
                address not in ipaddress.IPv6Network("2000::/3")
                or address.ipv4_mapped
                or address.sixtofour
                or address.teredo
            )
        )
    ):
        raise RetrievalError("unsafe_destination", "blocked")


async def validate_destination(
    url: str, resolver: Resolver = resolve_host
) -> tuple[httpx.URL, list[str]]:
    try:
        parsed = httpx.URL(normalize_url(url))
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port != (443 if parsed.scheme == "https" else 80):
            raise RetrievalError("unsafe_port", "blocked")
        hostname = parsed.host.lower().rstrip(".")
        if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
            raise RetrievalError("unsafe_destination", "blocked")
        try:
            literal = ipaddress.ip_address(hostname)
        except ValueError:
            addresses = await resolver(hostname, port)
        else:
            addresses = [str(literal)]
        if not addresses:
            raise RetrievalError("dns_failed")
        for address in addresses:
            validate_public_address(address)
        # IPv4 first: container networks often lack working IPv6.
        ordered = sorted(dict.fromkeys(addresses), key=lambda a: ipaddress.ip_address(a).version)
        return parsed, ordered
    except RetrievalError:
        raise
    except (ValueError, httpx.InvalidURL):
        raise RetrievalError("invalid_url", "blocked") from None
    except OSError:
        raise RetrievalError("dns_failed") from None


@dataclass
class Download:
    status: int
    headers: httpx.Headers
    body: bytes


class DocumentFetcher:
    def __init__(
        self,
        settings: Settings,
        *,
        resolver: Resolver = resolve_host,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.resolver = resolver
        self.client = httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            transport=transport,
            timeout=httpx.Timeout(10, connect=5),
            limits=httpx.Limits(max_connections=4, max_keepalive_connections=0),
        )
        self.robots: dict[str, Protego] = {}
        self.last_fetches: dict[str, float] = {}
        self.lock = asyncio.Lock()

    async def __aenter__(self) -> "DocumentFetcher":
        return self

    async def __aexit__(self, *_args) -> None:
        await self.client.aclose()

    async def _request_once(self, url: str, max_bytes: int, *, truncate: bool = False) -> Download:
        original, addresses = await validate_destination(url, self.resolver)
        for address in addresses:
            try:
                return await self._download(original, address, max_bytes, truncate)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
        raise RetrievalError("network_error")

    async def _download(
        self, original: httpx.URL, address: str, max_bytes: int, truncate: bool
    ) -> Download:
        target = original.copy_with(host=address)
        headers = {
            "Host": original.netloc.decode("ascii"),
            "User-Agent": USER_AGENT,
            "Accept": "text/html, application/xhtml+xml, application/pdf, text/plain",
            "Accept-Encoding": "identity",
            "Connection": "close",
        }
        self.client.cookies.clear()
        async with self.client.stream(
            "GET",
            target,
            headers=headers,
            extensions={"sni_hostname": original.host},
            follow_redirects=False,
        ) as response:
            if not response.is_success:
                return Download(response.status_code, response.headers, b"")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise RetrievalError("compressed_response_rejected", "unsupported")
            try:
                length = int(response.headers.get("content-length", "0"))
            except ValueError:
                raise RetrievalError("invalid_content_length") from None
            if length > max_bytes and not truncate:
                raise RetrievalError("document_too_large", "unsupported")
            chunks = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=65536):
                if len(chunks) + len(chunk) > max_bytes:
                    if not truncate:
                        raise RetrievalError("document_too_large", "unsupported")
                    chunks.extend(chunk[: max_bytes - len(chunks)])
                    break
                chunks.extend(chunk)
            return Download(response.status_code, response.headers, bytes(chunks))

    async def _rules(self, url: httpx.URL) -> Protego:
        origin = str(url.copy_with(path="/", query=None))
        if origin in self.robots:
            return self.robots[origin]
        current = str(url.copy_with(path="/robots.txt", query=None))
        for _attempt in range(self.settings.retrieval_max_redirects + 1):
            # RFC 9309: parse at least the first 500 KiB rather than rejecting a large file.
            response = await self._request_once(current, ROBOTS_MAX_BYTES, truncate=True)
            if response.status in REDIRECTS:
                redirected = httpx.URL(_location(current, response.headers.get("location", "")))
                # RFC 9309 lets robots.txt redirect across hosts (doi.org -> www.doi.org).
                if httpx.URL(current).scheme == "https" and redirected.scheme != "https":
                    raise RetrievalError("robots_insecure_redirect", "blocked")
                current = str(redirected)
                continue
            if response.status == 200:
                parser = Protego.parse(response.body.decode("utf-8", errors="replace"))
            elif 400 <= response.status < 500:
                # RFC 9309: an unavailable (4xx) robots.txt places no restrictions.
                parser = Protego.parse("")
            else:
                raise RetrievalError("robots_unavailable", "blocked")
            self.robots[origin] = parser
            return parser
        raise RetrievalError("robots_redirect_limit", "blocked")

    async def _respect_robots(
        self, url: httpx.URL, deadline: asyncio.Timeout, *, throttle: bool = True
    ) -> None:
        rules = await self._rules(url)
        if not rules.can_fetch(str(url), USER_AGENT):
            raise RetrievalError("robots_denied", "blocked")
        if rules.visit_time(USER_AGENT):
            raise RetrievalError("robots_visit_window_restricted", "blocked")
        interval = max(
            self.settings.retrieval_min_interval_seconds, rules.crawl_delay(USER_AGENT) or 0
        )
        rate = rules.request_rate(USER_AGENT)
        if rate and rate.requests > 0:
            if rate.start_time is not None or rate.end_time is not None:
                raise RetrievalError("robots_visit_window_restricted", "blocked")
            interval = max(interval, rate.seconds / rate.requests)
        if interval > self.settings.retrieval_max_crawl_delay_seconds:
            raise RetrievalError("robots_crawl_delay_too_long", "blocked")
        last = self.last_fetches.get(url.host)
        delay = last + interval - monotonic() if throttle and last is not None else 0
        if delay > 0:
            # Politeness waits must not consume the network time budget.
            when = deadline.when()
            if when is not None:
                deadline.reschedule(when + delay)
            await asyncio.sleep(delay)

    async def fetch(self, url: str) -> RetrievedDocument:
        try:
            async with (
                self.lock,
                asyncio.timeout(self.settings.retrieval_timeout_seconds) as deadline,
            ):
                try:
                    current = normalize_url(url)
                except ValueError:
                    raise RetrievalError("invalid_url", "blocked") from None
                previous_host: str | None = None
                for _attempt in range(self.settings.retrieval_max_redirects + 1):
                    parsed, _addresses = await validate_destination(current, self.resolver)
                    # A same-host redirect hop is one logical fetch, not a new visit.
                    await self._respect_robots(
                        parsed, deadline, throttle=parsed.host != previous_host
                    )
                    previous_host = parsed.host
                    response = await self._request_once(current, self.settings.retrieval_max_bytes)
                    self.last_fetches[parsed.host] = monotonic()
                    if response.status in REDIRECTS:
                        location = response.headers.get("location")
                        if not location:
                            raise RetrievalError("invalid_redirect")
                        redirected = _location(current, location)
                        if parsed.scheme == "https" and httpx.URL(redirected).scheme != "https":
                            raise RetrievalError("insecure_redirect", "blocked")
                        current = redirected
                        continue
                    if response.status in {401, 402, 403}:
                        raise RetrievalError("access_restricted", "blocked")
                    if response.status != 200:
                        raise RetrievalError("document_http_error")
                    if "noai" in response.headers.get("x-robots-tag", "").lower():
                        raise RetrievalError("publisher_restriction", "blocked")
                    content_type = (
                        response.headers.get("content-type", "").split(";", 1)[0].lower().strip()
                    )
                    extracted = await asyncio.to_thread(
                        extract_document,
                        response.body,
                        content_type,
                        self.settings.retrieval_max_pdf_pages,
                    )
                    return RetrievedDocument(
                        **extracted.model_dump(),
                        url=current,
                        content_hash=hashlib.sha256(response.body).hexdigest(),
                        text_hash=hashlib.sha256(extracted.text.encode("utf-8")).hexdigest(),
                    )
                raise RetrievalError("redirect_limit", "blocked")
        except RetrievalError:
            raise
        except TimeoutError:
            raise RetrievalError("retrieval_timeout") from None
        except httpx.HTTPError:
            raise RetrievalError("network_error") from None
        except httpx.InvalidURL:
            raise RetrievalError("invalid_url", "blocked") from None
        except ValueError:
            raise RetrievalError("unreadable_document") from None
