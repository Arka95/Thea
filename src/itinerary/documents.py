"""Read itinerary documents into ordered text for structured extraction.

Format-specific readers handle HTML, PDF, Word and plain text. Shared cleanup
removes blank lines and bounds the text passed to the language-model backend,
giving extraction a consistent input across supported document formats.
"""

from __future__ import annotations

import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory

_BLOCK_TAGS = {
    "article",
    "blockquote",
    "dd",
    "div",
    "dt",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "p",
    "pre",
    "section",
    "table",
    "td",
    "th",
    "tr",
}


class HtmlTextReader(HTMLParser):
    """Collect readable HTML text using structural separators and entity decoding.

    Block and table boundaries become line breaks, link targets accompany their
    text, and a depth counter selects visible content outside script/style blocks.
    """

    def __init__(self):
        """Initialize entity decoding, collected text and hidden-element depth."""
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden_depth = 0
        self.tables = []

    def handle_starttag(self, tag, attrs):
        """Track hidden elements, add block separators and retain visible link targets."""
        if tag in {"script", "style"}:
            self.hidden_depth += 1
        if not self.hidden_depth and (tag == "br" or tag in _BLOCK_TAGS):
            self.parts.append("\n")
        if not self.hidden_depth and tag == "table":
            self.tables.append(
                {"headers": [], "column": 0, "header_start": None, "simple_columns": True}
            )
        elif not self.hidden_depth and self.tables:
            table = self.tables[-1]
            if tag in {"td", "th"} and any(
                value != "1" for key, value in attrs if key in {"colspan", "rowspan"}
            ):
                table["simple_columns"] = False
            if tag == "tr":
                table["column"] = 0
            elif tag == "th":
                table["header_start"] = len(self.parts)
            elif (
                tag == "td" and table["simple_columns"] and table["column"] < len(table["headers"])
            ):
                self.parts.append(table["headers"][table["column"]] + ":\n")
        if not self.hidden_depth and tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.parts.append(f" [link: {href}] ")

    def handle_endtag(self, tag):
        """Update hidden-element depth and add separators after visible blocks."""
        if tag in {"script", "style"}:
            self.hidden_depth = max(0, self.hidden_depth - 1)
        if not self.hidden_depth and self.tables:
            table = self.tables[-1]
            if tag == "th" and table["header_start"] is not None:
                header = " ".join("".join(self.parts[table["header_start"] :]).split())
                table["headers"].append(header)
                table["header_start"] = None
            if tag in {"td", "th"}:
                table["column"] += 1
            elif tag == "table":
                self.tables.pop()
        if not self.hidden_depth and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        """Append text encountered at the visible document depth."""
        if not self.hidden_depth:
            self.parts.append(data)


class ItineraryDocumentReader:
    """Select a text reader from a local document's file extension.

    Each adapter supplies text in reading order. Shared normalization produces a
    compact input and reports empty or oversized documents before model execution.
    """

    def read(self, path: str) -> str:
        """Read a supported document, normalize whitespace and validate its text length."""
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Itinerary document not found: {source}")
        suffix = source.suffix.lower()
        if suffix in {".html", ".htm"}:
            parser = HtmlTextReader()
            parser.feed(source.read_text(encoding="utf-8-sig"))
            text = "".join(parser.parts)
        elif suffix == ".pdf":
            from pypdf import PdfReader

            text = "\n\n".join(page.extract_text() or "" for page in PdfReader(source).pages)
        elif suffix == ".docx":
            text = self._read_docx(source)
        elif suffix == ".doc":
            text = self._read_legacy_word(source)
        elif suffix in {".txt", ".md"}:
            text = source.read_text(encoding="utf-8-sig")
        else:
            raise ValueError("Supported itinerary formats: HTML, PDF, DOCX, DOC, TXT and MD.")
        text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if not text:
            raise ValueError("Itinerary has no extractable text; OCR is not supported.")
        if len(text) > 120_000:
            raise ValueError("Itinerary exceeds 120,000 characters; split the document first.")
        return text

    def _read_docx(self, source: Path) -> str:
        """Walk Word paragraphs and nested table cells in document order."""
        from docx import Document
        from docx.table import Table

        def blocks(container):
            """Flatten paragraphs and table rows using newline and cell separators."""
            result = []
            for block in container.iter_inner_content():
                if isinstance(block, Table):
                    for row in block.rows:
                        result.append(" | ".join(blocks(cell) for cell in row.cells))
                else:
                    result.append(block.text)
            return "\n".join(result)

        return blocks(Document(source))

    def _read_legacy_word(self, source: Path) -> str:
        """Read legacy DOC through a temporary LibreOffice DOCX conversion.

        A temporary profile isolates converter state, and a 60-second timeout
        bounds the conversion before the standard Word reader processes its output.
        """
        executable = shutil.which("soffice")
        if not executable:
            raise ValueError("Legacy .doc needs LibreOffice on PATH; alternatively save as DOCX.")
        with TemporaryDirectory(prefix="thea-itinerary-") as directory:
            root = Path(directory)
            profile = (root / "profile").as_uri()
            subprocess.run(
                [
                    executable,
                    f"-env:UserInstallation={profile}",
                    "--headless",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    str(root),
                    str(source),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
            converted = root / f"{source.stem}.docx"
            if not converted.is_file():
                raise ValueError("LibreOffice did not produce the expected DOCX.")
            return self._read_docx(converted)
