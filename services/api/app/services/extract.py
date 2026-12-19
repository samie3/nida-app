"""Text extraction + chunking for knowledge documents (txt, md, csv, pdf, docx)."""

import io
import re

SUPPORTED = {".txt", ".md", ".csv", ".pdf", ".docx"}


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith((".txt", ".md", ".csv")):
        for enc in ("utf-8-sig", "cp1256"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("latin-1")
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    if name.endswith(".docx"):
        from docx import Document

        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    raise ValueError("unsupported_file_type")


def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Split on paragraph boundaries into ~size-char chunks with a little overlap for context."""
    text = re.sub(r"[ \t]+", " ", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for p in paras:
        while len(p) > size:  # very long paragraph: hard split
            head, p = p[:size], p[size - overlap :]
            if current:
                chunks.append(current)
                current = ""
            chunks.append(head)
        if len(current) + len(p) + 1 > size and current:
            chunks.append(current)
            current = current[-overlap:] + " " + p if overlap else p
        else:
            current = (current + "\n" + p).strip()
    if current.strip():
        chunks.append(current.strip())
    return chunks
