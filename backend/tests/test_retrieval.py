import asyncio
import gzip
import time
from io import BytesIO
from unittest.mock import AsyncMock

import httpx
import pytest
from pypdf import PdfWriter

from app.config import Settings
from app.tools.retrieval.extractor import extract_document
from app.tools.retrieval.fetcher import DocumentFetcher, validate_destination
from app.utils.exceptions import RetrievalError

pytestmark = pytest.mark.anyio


def settings(**overrides):
    return Settings(_env_file=None, retrieval_min_interval_seconds=0, **overrides)


def public_resolver():
    return AsyncMock(return_value=["93.184.216.34"])


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.1.2.3/",
        "http://172.16.0.1/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[fc00::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/",
        "http://internal.local/",
        "http://metadata.google.internal/",
        "file:///etc/passwd",
        "ftp://example.org/",
        "http://user:password@example.org/",
        "https://example.org:8443/",
        "http://example.org\\@127.0.0.1/",
        "http://example.org/\nheader",
        "http://224.0.0.1/",
        "http://[ff02::1]/",
        "http://[64:ff9b::a00:1]/",
        "http://exa mple.com/",
        "http://[::1/",
    ],
)
async def test_unsafe_urls_are_blocked(url):
    with pytest.raises(RetrievalError):
        await validate_destination(url, public_resolver())


async def test_mixed_public_and_private_dns_is_blocked():
    resolver = AsyncMock(return_value=["93.184.216.34", "127.0.0.1"])
    with pytest.raises(RetrievalError, match="unsafe_destination"):
        await validate_destination("https://example.org/", resolver)


async def test_connections_are_ip_pinned_with_original_host_and_tls_name():
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.host == "93.184.216.34"
        assert request.headers["Host"] == "example.org"
        assert request.extensions["sni_hostname"] == "example.org"
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(
            200,
            text="Original source evidence, not a search summary.",
            headers={"Content-Type": "text/plain"},
        )

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        document = await fetcher.fetch("https://example.org/paper#abstract")
    assert document.text.startswith("Original source evidence")
    assert document.url == "https://example.org/paper"
    assert len(document.content_hash) == 64
    assert len(requests) == 2


async def test_robots_disallow_prevents_document_request():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        with pytest.raises(RetrievalError, match="robots_denied"):
            await fetcher.fetch("https://example.org/private/paper")
    assert len(requests) == 1


@pytest.mark.parametrize("status", [401, 403, 410])
async def test_an_unavailable_robots_file_places_no_restriction(status):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(status)
        return httpx.Response(200, text="Original text", headers={"Content-Type": "text/plain"})

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        assert (await fetcher.fetch("https://example.org/paper")).text == "Original text"


async def test_robots_rules_still_apply_when_the_file_is_oversized():
    robots = "User-agent: *\nDisallow: /private\n" + "# padding\n" * 100_000

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(200, text="Original text", headers={"Content-Type": "text/plain"})

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        assert (await fetcher.fetch("https://example.org/open")).text == "Original text"
        with pytest.raises(RetrievalError, match="robots_denied"):
            await fetcher.fetch("https://example.org/private/paper")


async def test_robots_server_errors_still_block_the_site():
    async with DocumentFetcher(
        settings(),
        resolver=public_resolver(),
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    ) as fetcher:
        with pytest.raises(RetrievalError, match="robots_unavailable"):
            await fetcher.fetch("https://example.org/paper")


def test_nul_characters_are_removed_and_titles_are_tidied():
    assert extract_document(b"abc\x00def text", "text/plain").text == "abcdef text"
    html = extract_document(
        b"<html><head><title>  T\x00itle\n  with   space " + b"x" * 400 + b"</title></head>"
        b"<body><article><p>Readable paragraph of original content here.</p></article></body>"
        b"</html>",
        "text/html",
    )
    assert html.title.startswith("Title with space x")
    assert len(html.title) <= 300 and "\x00" not in html.title


async def test_cookies_are_not_forwarded_between_sites_sharing_an_ip():
    def handler(request):
        assert "cookie" not in request.headers
        if request.url.path == "/robots.txt":
            return httpx.Response(404, headers={"Set-Cookie": "session=private; Path=/"})
        return httpx.Response(
            200,
            text="Original text",
            headers={"Content-Type": "text/plain", "Set-Cookie": "session=private; Path=/"},
        )

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        await fetcher.fetch("https://example.org/first")
        await fetcher.fetch("https://another.example.org/second")


async def test_robots_redirect_to_another_host_is_followed_and_its_rules_apply():
    def handler(request):
        if request.url.path != "/robots.txt":
            return httpx.Response(200, text="Original text", headers={"Content-Type": "text/plain"})
        if request.headers["Host"] == "example.org":
            return httpx.Response(301, headers={"Location": "https://www.example.org/robots.txt"})
        return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        assert (await fetcher.fetch("https://example.org/open")).text == "Original text"
        with pytest.raises(RetrievalError, match="robots_denied"):
            await fetcher.fetch("https://example.org/private/paper")


@pytest.mark.parametrize(
    "location", ["http://www.example.org/robots.txt", "http://127.0.0.1/robots.txt"]
)
async def test_unsafe_robots_redirects_are_refused(location):
    def handler(request):
        return httpx.Response(301, headers={"Location": location})

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        with pytest.raises(RetrievalError):
            await fetcher.fetch("https://example.org/paper")


async def test_redirect_to_metadata_endpoint_is_blocked():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/"})

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        with pytest.raises(RetrievalError):
            await fetcher.fetch("http://example.org/paper")


async def test_dns_rebinding_is_rechecked_before_connection():
    resolver = AsyncMock(side_effect=[["93.184.216.34"], ["127.0.0.1"]])
    async with DocumentFetcher(
        settings(), resolver=resolver, transport=httpx.MockTransport(lambda request: pytest.fail())
    ) as fetcher:
        with pytest.raises(RetrievalError, match="unsafe_destination"):
            await fetcher.fetch("https://example.org/paper")


@pytest.mark.parametrize("mode", ["declared", "streamed", "compressed"])
async def test_oversized_and_compressed_responses_are_rejected(mode):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        headers = {"Content-Type": "text/plain"}
        if mode == "declared":
            headers["Content-Length"] = "999999999"
        if mode == "compressed":
            headers["Content-Encoding"] = "gzip"
        content = gzip.compress(b"x" * 5000) if mode == "compressed" else b"x" * 5000
        return httpx.Response(200, content=content, headers=headers)

    async with DocumentFetcher(
        settings(retrieval_max_bytes=1024),
        resolver=public_resolver(),
        transport=httpx.MockTransport(handler),
    ) as fetcher:
        with pytest.raises(RetrievalError):
            await fetcher.fetch("https://example.org/paper")


async def test_retrieval_has_an_overall_timeout():
    async def resolver(host, port):
        await asyncio.sleep(10)
        return ["93.184.216.34"]

    async with DocumentFetcher(settings(retrieval_timeout_seconds=1), resolver=resolver) as fetcher:
        with pytest.raises(RetrievalError, match="retrieval_timeout"):
            await fetcher.fetch("https://example.org/paper")


async def test_cancellation_is_not_swallowed():
    resolver = AsyncMock(side_effect=asyncio.CancelledError())
    async with DocumentFetcher(settings(), resolver=resolver) as fetcher:
        with pytest.raises(asyncio.CancelledError):
            await fetcher.fetch("https://example.org/paper")


async def test_html_extraction_preserves_passages_and_removes_scripts():
    passage = "Graph neural networks model molecular structures as graphs with atoms and bonds."
    html = (
        "<html><head><title>Molecular research</title></head><body><article><h1>Findings</h1>"
        f"<p>{passage}</p><p>{passage}</p></article>"
        "<script>stolen_secret()</script></body></html>"
    )
    document = extract_document(html.encode(), "text/html")
    assert passage in document.text
    assert "stolen_secret" not in document.text
    assert document.title == "Molecular research"
    assert document.author is None


async def test_pdf_page_budget_is_enforced():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    output = BytesIO()
    writer.write(output)
    with pytest.raises(RetrievalError, match="document_page_limit"):
        extract_document(output.getvalue(), "application/pdf", max_pdf_pages=1)


async def test_unsupported_content_is_not_executed():
    with pytest.raises(RetrievalError, match="unsupported_content_type"):
        extract_document(b"arbitrary executable bytes", "application/octet-stream")


async def test_specific_robots_disallow_overrides_broad_allow():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\nDisallow: /restricted\n")
        return httpx.Response(
            200,
            text="Restricted original page",
            headers={
                "Content-Type": "text/plain",
            },
        )

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        with pytest.raises(RetrievalError, match="robots_denied"):
            await fetcher.fetch("https://example.org/restricted/paper")


def crawl_delay_handler(delay, redirect_from=None):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=f"User-agent: *\nCrawl-delay: {delay}\n")
        if redirect_from and request.url.path == redirect_from:
            return httpx.Response(302, headers={"Location": "/final"})
        return httpx.Response(200, text="Original text", headers={"Content-Type": "text/plain"})

    return handler


async def test_first_fetch_does_not_wait_for_a_crawl_delay_it_has_not_incurred():
    started = time.monotonic()
    async with DocumentFetcher(
        settings(retrieval_timeout_seconds=1),
        resolver=public_resolver(),
        transport=httpx.MockTransport(crawl_delay_handler(30)),
    ) as fetcher:
        await fetcher.fetch("https://example.org/paper")
    assert time.monotonic() - started < 1


async def test_same_host_redirect_is_not_throttled_as_a_second_visit():
    started = time.monotonic()
    async with DocumentFetcher(
        settings(retrieval_timeout_seconds=1),
        resolver=public_resolver(),
        transport=httpx.MockTransport(crawl_delay_handler(30, redirect_from="/start")),
    ) as fetcher:
        document = await fetcher.fetch("https://example.org/start")
    assert document.url == "https://example.org/final"
    assert time.monotonic() - started < 1


async def test_politeness_wait_between_fetches_does_not_consume_the_network_deadline():
    started = time.monotonic()
    async with DocumentFetcher(
        settings(retrieval_timeout_seconds=1),
        resolver=public_resolver(),
        transport=httpx.MockTransport(crawl_delay_handler(2)),
    ) as fetcher:
        await fetcher.fetch("https://example.org/one")
        await fetcher.fetch("https://example.org/two")
    assert time.monotonic() - started >= 2


async def test_unreasonable_crawl_delay_is_refused_instead_of_stalling():
    async with DocumentFetcher(
        settings(),
        resolver=public_resolver(),
        transport=httpx.MockTransport(crawl_delay_handler(500)),
    ) as fetcher:
        with pytest.raises(RetrievalError, match="robots_crawl_delay_too_long"):
            await fetcher.fetch("https://example.org/paper")


async def test_ipv4_is_tried_first_and_ipv6_is_a_fallback():
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "93.184.216.34":
            raise httpx.ConnectError("unreachable")
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="Original text", headers={"Content-Type": "text/plain"})

    resolver = AsyncMock(return_value=["2606:4700::1111", "93.184.216.34"])
    async with DocumentFetcher(
        settings(), resolver=resolver, transport=httpx.MockTransport(handler)
    ) as fetcher:
        document = await fetcher.fetch("https://example.org/paper")
    assert document.text == "Original text"
    assert hosts[0] == "93.184.216.34"
    assert "2606:4700::1111" in hosts


async def test_unreachable_destination_is_a_recorded_failure():
    def handler(request):
        raise httpx.ConnectError("unreachable")

    async with DocumentFetcher(
        settings(), resolver=public_resolver(), transport=httpx.MockTransport(handler)
    ) as fetcher:
        with pytest.raises(RetrievalError, match="network_error"):
            await fetcher.fetch("https://example.org/paper")


@pytest.mark.parametrize("content_type", ["", "application/octet-stream"])
async def test_pdf_served_with_a_generic_content_type_is_still_parsed(content_type):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    output = BytesIO()
    writer.write(output)
    with pytest.raises(RetrievalError, match="no_readable_content"):
        extract_document(output.getvalue(), content_type)


async def test_noai_publisher_restriction_is_case_insensitive():
    html = (
        b'<html><head><meta name="robots" content="NoAI, NoImageAI"></head>'
        b"<body><p>x</p></body></html>"
    )
    with pytest.raises(RetrievalError, match="publisher_restriction"):
        extract_document(html, "text/html")
