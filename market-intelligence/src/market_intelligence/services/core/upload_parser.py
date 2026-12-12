"""Bounded extraction of text from authorized plain-text and PDF uploads."""

from __future__ import annotations

from io import BytesIO
from pathlib import PurePath

from pypdf import PdfReader

SUPPORTED_UPLOAD_TYPES = {
    "application/pdf": {".pdf"},
    "text/plain": {".txt", ".md"},
}


def normalize_upload_name(file_name: str) -> str:
    normalized = PurePath(file_name.replace("\\", "/")).name.strip()
    if not normalized or normalized in {".", ".."}:
        raise ValueError("The uploaded file must have a valid file name.")
    return normalized[:200]


def validate_upload_type(file_name: str, content_type: str) -> str:
    media_type = content_type.split(";", maxsplit=1)[0].strip().lower()
    extension = PurePath(file_name).suffix.lower()
    if extension not in SUPPORTED_UPLOAD_TYPES.get(media_type, set()):
        raise ValueError("Only PDF and UTF-8 plain-text uploads are supported.")
    return media_type


def extract_upload_text(
    data: bytes,
    *,
    file_name: str,
    content_type: str,
    max_pages: int,
) -> str:
    media_type = validate_upload_type(file_name, content_type)
    if media_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("The uploaded PDF file has an invalid header.")
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if len(reader.pages) > max_pages:
                raise ValueError("The PDF exceeds the configured page limit.")
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except ValueError:
            raise
        except Exception as error:
            raise ValueError("The uploaded PDF could not be read.") from error
    else:
        if b"\x00" in data:
            raise ValueError("The uploaded text file contains binary data.")
        try:
            text = data.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError as error:
            raise ValueError("Text uploads must be encoded as UTF-8.") from error
    if not text.strip():
        raise ValueError("The uploaded file does not contain extractable text.")
    return text
