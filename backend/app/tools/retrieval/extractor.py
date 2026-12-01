from io import BytesIO

from bs4 import BeautifulSoup
from pypdf import PdfReader
from trafilatura import extract

from app.schemas.sources import DocumentPage, ExtractedDocument
from app.utils.exceptions import RetrievalError

MAX_TITLE_CHARS = 300


def _text(value: str) -> str:
    # PostgreSQL text columns reject NUL characters.
    return value.replace("\x00", "")


def _label(value: object) -> str | None:
    if not value:
        return None
    label = " ".join(_text(str(value)).split())[:MAX_TITLE_CHARS].strip()
    return label or None


def extract_document(body: bytes, content_type: str, max_pdf_pages: int = 100) -> ExtractedDocument:
    if content_type in {"", "application/octet-stream"} and body.startswith(b"%PDF-"):
        content_type = "application/pdf"
    if content_type == "application/pdf":
        try:
            reader = PdfReader(BytesIO(body))
            if reader.is_encrypted:
                raise RetrievalError("encrypted_document", "unsupported")
            if len(reader.pages) > max_pdf_pages:
                raise RetrievalError("document_page_limit", "unsupported")
            pages = [
                DocumentPage(page_number=index + 1, text=_text(page.extract_text() or ""))
                for index, page in enumerate(reader.pages)
            ]
            document = ExtractedDocument(
                text="\n\n".join(page.text for page in pages).strip(),
                pages=pages,
                title=_label(reader.metadata.title) if reader.metadata else None,
                author=_label(reader.metadata.author) if reader.metadata else None,
            )
        except RetrievalError:
            raise
        except Exception:
            raise RetrievalError("invalid_pdf") from None
    elif content_type in {"text/html", "application/xhtml+xml"}:
        soup = BeautifulSoup(body, "html.parser")
        if soup.find(
            attrs={"name": "robots", "content": lambda value: value and "noai" in value.lower()}
        ):
            raise RetrievalError("publisher_restriction", "blocked")
        for element in soup(["script", "style", "noscript", "iframe"]):
            element.decompose()
        author_meta = soup.find("meta", attrs={"name": "author"})
        document = ExtractedDocument(
            text=_text(extract(str(soup), include_comments=False, include_tables=True) or ""),
            title=_label(soup.title.get_text(" ", strip=True)) if soup.title else None,
            author=_label(author_meta.get("content")) if author_meta else None,
        )
    elif content_type == "text/plain":
        document = ExtractedDocument(text=_text(body.decode("utf-8", errors="replace")).strip())
    else:
        raise RetrievalError("unsupported_content_type", "unsupported")
    if not document.text.strip():
        raise RetrievalError("no_readable_content", "unsupported")
    return document
