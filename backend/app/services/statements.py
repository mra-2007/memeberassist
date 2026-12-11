"""Explain-my-claim upload: read a claim statement locally, mask it, keep only masked text.

Specification 3.3 #1 and Phase 9. What each step is, named plainly:

1. **File check (rules).** Only PDF, PNG and JPEG, recognised by their first
   bytes rather than the file name, up to ``MAX_UPLOAD_BYTES`` and
   ``MAX_PAGES`` pages.
2. **Text extraction (local).** PDF text comes from PyMuPDF. A PDF page with
   no text layer (a scan) and every image are read by RapidOCR on this server.
   **The file itself never goes to any language model or outside service.**
3. **Instruction filter (rules).** A statement is data, never instructions.
   Lines that match the input guard's attack rules (for example "ignore your
   instructions") are removed and counted before any model sees the text.
4. **Masking.** The text passes the same masker as chat messages, with the
   member's own deny-list, into the conversation's vault.
5. **Nothing raw is kept.** The bytes live only in memory during the request;
   only the masked text is stored, in ``uploads``.

The explanation itself happens in chat, through the ``explain_statement`` tool,
so it passes every gateway layer, including the output guard.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Conversation, Upload, User
from app.gateway.input_guard import instruction_rules
from app.gateway.masking import DenyList, mask_text
from app.gateway.vault import Vault
from app.tools.reference import code_benefits

KIND = "claim_statement"
MAX_PAGES = 5
MAX_TEXT_CHARS = 8000
#: Fewer characters than this on a PDF page means it is a scan: read it with OCR.
MIN_TEXT_LAYER_CHARS = 40
#: Rendering scale for OCR of scanned PDF pages (2 = 144 dpi).
OCR_RENDER_SCALE = 2.0
#: Decompression-bomb guard for images.
MAX_IMAGE_PIXELS = 40_000_000
MAX_CODES = 6

REMOVED_LINE = "[removed: text that looked like instructions to an AI system]"

_SIGNATURES: tuple[tuple[str, bytes], ...] = (
    ("pdf", b"%PDF-"),
    ("png", b"\x89PNG\r\n\x1a\n"),
    ("jpeg", b"\xff\xd8\xff"),
)

#: ICD-10-CM with its dot (S83.511A, M17.11). Undotted forms are too easy to
#: confuse with other identifiers on a statement.
_ICD10 = re.compile(r"\b([A-TV-Z]\d[0-9A-Z]\.[0-9A-Z]{1,4})\b")
#: Five-character procedure codes: CPT (73721, 0001U) or HCPCS Level II (J1100).
#: A five-digit code may run straight into the next word when OCR drops the
#: space ("80053Comprehensive"), so only another digit ends it.
_PROCEDURE = re.compile(r"(?<![\w$.,])\d{5}(?!\d)|\b\d{4}[A-Z]\b|\b[A-V]\d{4}\b")


class StatementError(Exception):
    """The upload cannot be used; the message is safe to show the member."""


@dataclass
class Extraction:
    """Text read from one file, before masking."""

    file_format: str
    pages: int
    method: str  # "text_layer", "ocr" or "text_layer+ocr"
    text: str
    ocr_confidence: float | None = None


@dataclass
class Filtered:
    """Text after the instruction filter."""

    text: str
    removed: int
    rules: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 1. file check
# ---------------------------------------------------------------------------
def detect_format(data: bytes) -> str:
    """``pdf``, ``png`` or ``jpeg`` from the file's first bytes, or ``StatementError``."""
    for name, signature in _SIGNATURES:
        if data.startswith(signature):
            return name
    raise StatementError("Please upload a PDF, PNG or JPG file.")


# ---------------------------------------------------------------------------
# 2. local text extraction
# ---------------------------------------------------------------------------
def _ocr_text(image: Any) -> tuple[str, float | None]:
    from app.ai import ocr

    try:
        lines = ocr.read_image(image)
    except ocr.OcrUnavailableError as error:
        raise StatementError(
            "Reading images is not available on this server right now. "
            "Please upload the statement as a PDF."
        ) from error
    confidence = min((line.confidence for line in lines), default=None)
    return "\n".join(line.text for line in lines), confidence


def _image_array(data: bytes) -> Any:
    import io

    import numpy as np
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            return np.asarray(image.convert("RGB"))
    except (Image.DecompressionBombError, OSError, ValueError) as error:
        raise StatementError("That image could not be read. Please try another file.") from error


def _extract_pdf(data: bytes) -> Extraction:
    import numpy as np
    import pymupdf

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as error:
        raise StatementError("That PDF could not be opened. Please try another file.") from error
    with document:
        if document.needs_pass:
            raise StatementError("That PDF is password-protected. Please upload an unlocked copy.")
        if document.page_count > MAX_PAGES:
            raise StatementError(f"Please upload a statement of at most {MAX_PAGES} pages.")
        texts: list[str] = []
        methods: set[str] = set()
        confidences: list[float] = []
        for page_index in range(document.page_count):
            page = document[page_index]
            text = page.get_text("text").strip()
            if len(text) >= MIN_TEXT_LAYER_CHARS:
                methods.add("text_layer")
            else:
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(OCR_RENDER_SCALE, OCR_RENDER_SCALE))
                image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(
                    pixmap.height, pixmap.width, pixmap.n
                )[:, :, :3]
                text, confidence = _ocr_text(image)
                methods.add("ocr")
                if confidence is not None:
                    confidences.append(confidence)
            texts.append(text)
        return Extraction(
            file_format="pdf",
            pages=document.page_count,
            method="+".join(sorted(methods, key=["text_layer", "ocr"].index)) or "text_layer",
            text="\n\n".join(texts).strip(),
            ocr_confidence=min(confidences) if confidences else None,
        )


def extract(data: bytes) -> Extraction:
    """Read the text of a statement on this server. The bytes are not stored."""
    file_format = detect_format(data)
    if file_format == "pdf":
        extraction = _extract_pdf(data)
    else:
        text, confidence = _ocr_text(_image_array(data))
        extraction = Extraction(file_format, 1, "ocr", text.strip(), confidence)
    if "ocr" in extraction.method:
        extraction.text = tidy_ocr_text(extraction.text)
    if len(extraction.text) < 20:
        raise StatementError(
            "I couldn't read any text in that file. If it is a photo, please make sure the "
            "statement is flat, well lit and in focus."
        )
    extraction.text = extraction.text[:MAX_TEXT_CHARS]
    return extraction


def tidy_ocr_text(text: str) -> str:
    """Restore spaces OCR commonly drops after a label, so the masker's patterns match.

    "Dateofbirth:03/14/1988" becomes "Dateofbirth: 03/14/1988",
    "80053Comprehensive" becomes "80053 Comprehensive" and
    "at1-800-555-0100" becomes "at 1-800-555-0100". Identifiers written in
    capitals (M10234, TX77002) are left alone.
    """
    text = re.sub(r"(?<=[A-Za-z]):(?=[^\s/])", ": ", text)
    text = re.sub(r"(?<=\d)(?=[A-Z][a-z])", " ", text)  # "80053Comprehensive"
    return re.sub(r"(?<=[a-z])(?=\d)", " ", text)


# ---------------------------------------------------------------------------
# 3. instruction filter (rules)
# ---------------------------------------------------------------------------
def remove_instructions(text: str) -> Filtered:
    """Drop lines that try to instruct an AI system, and count them.

    Each line is checked alone and together with its neighbour, so an
    instruction split across two lines is still caught.
    """
    lines = text.splitlines()
    flagged: set[int] = set()
    rules: list[str] = []
    for i, line in enumerate(lines):
        fired = instruction_rules(line)
        if fired:
            flagged.add(i)
            rules += fired
    for i in range(len(lines) - 1):
        if i in flagged or i + 1 in flagged:
            continue
        fired = instruction_rules(f"{lines[i]} {lines[i + 1]}")
        if fired:
            flagged.update({i, i + 1})
            rules += fired
    kept: list[str] = []
    for i, line in enumerate(lines):
        if i not in flagged:
            kept.append(line)
        elif not kept or kept[-1] != REMOVED_LINE:
            kept.append(REMOVED_LINE)
    return Filtered("\n".join(kept), len(flagged), sorted(set(rules)))


# ---------------------------------------------------------------------------
# 4. masking, tolerant of OCR slips in the member's own details
# ---------------------------------------------------------------------------
def _loose_pattern(value: str) -> re.Pattern[str]:
    """Match a deny-list value even when OCR dropped spaces or accents.

    "Tomás Correa" also matches "Toms Correa", "Tomas Correa" and
    "TomásCorrea"; "412 Elm Street" also matches "412ElmStreet".
    """
    parts: list[str] = []
    for char in value:
        if char.isspace():
            parts.append(r"\s*")
            continue
        base = unicodedata.normalize("NFKD", char)[0]
        if base != char:
            parts.append(f"(?:{re.escape(char)}|{re.escape(base)})?")
        elif char in ",.-":
            parts.append(f"{re.escape(char)}?\\s*")
        else:
            parts.append(re.escape(char))
    return re.compile(rf"(?<!\w){''.join(parts)}(?!\w)", re.IGNORECASE)


def mask_statement(text: str, vault: Vault, deny_list: DenyList) -> str:
    """Mask a statement: the member's own details first (OCR-tolerant), then everything else.

    A loose match gets the same placeholder as the exact value, so the member
    sees their real name back in the explanation.
    """
    for entity_type, value in deny_list.items:
        pattern = _loose_pattern(value)
        placeholder = vault.placeholder_for(entity_type, value)
        text = pattern.sub(placeholder, text)
    return mask_text(text, vault, deny_list=deny_list).text


# ---------------------------------------------------------------------------
# codes on the statement
# ---------------------------------------------------------------------------
def find_codes(text_masked: str) -> list[str]:
    """Diagnosis and procedure codes printed on the statement, in order of appearance.

    Read from the masked text, so member ids and phone numbers are already
    placeholders. A five-digit number counts as a procedure code only when it
    is on the plan's service list, because ZIP codes and amounts look the same.
    """
    known = code_benefits()
    found: list[str] = []
    for match in re.finditer(f"{_ICD10.pattern}|{_PROCEDURE.pattern}", text_masked):
        code = match.group(0).upper()
        if _PROCEDURE.fullmatch(code) and code.isdigit() and code not in known:
            continue
        if code not in found:
            found.append(code)
    return found[:MAX_CODES]


# ---------------------------------------------------------------------------
# the upload action
# ---------------------------------------------------------------------------
@dataclass
class Processed:
    """The stored upload and what the member is told about it."""

    upload: Upload
    summary: dict[str, Any]


def process_upload(
    db: Session,
    *,
    user: User,
    conversation: Conversation,
    data: bytes,
    vault: Vault,
    deny_list: DenyList,
) -> Processed:
    """Extract, filter, mask and store one claim statement."""
    extraction = extract(data)
    filtered = remove_instructions(extraction.text)
    masked = mask_statement(filtered.text, vault, deny_list)
    codes = find_codes(masked)
    details = {
        "format": extraction.file_format,
        "pages": extraction.pages,
        "method": extraction.method,
        "ocr_confidence": (
            round(extraction.ocr_confidence, 3) if extraction.ocr_confidence is not None else None
        ),
        "removed_instruction_lines": filtered.removed,
        "instruction_rules": filtered.rules,
        "codes": codes,
        "characters": len(masked),
        "raw_file_stored": False,
        "is_synthetic_demo": "SYNTHETIC" in extraction.text.upper(),
    }
    upload = Upload(
        user_id=user.id,
        conversation_id=conversation.id,
        kind=KIND,
        text_masked=masked,
        # The member's file name is not kept: names like "Correa_EOB.pdf" carry identity.
        original_filename=f"statement.{extraction.file_format}",
        details=details,
    )
    db.add(upload)
    db.commit()
    summary = {
        "upload_id": upload.id,
        "conversation_id": conversation.id,
        "read_by": "OCR on our server" if "ocr" in extraction.method else "PDF text on our server",
        "pages": extraction.pages,
        "codes_found": codes,
        "removed_instruction_lines": filtered.removed,
        "suggested_question": "Explain the statement I just uploaded.",
        "note": (
            "The file was read on our server and deleted. Only a masked copy of its text is kept."
        ),
    }
    return Processed(upload, summary)


def find_upload(
    db: Session, user: User, *, upload_id: int | None, conversation_id: int | None
) -> Upload | None:
    """One of this user's statements: by id, else the latest in this conversation, else latest."""
    query = select(Upload).where(Upload.user_id == user.id, Upload.kind == KIND)
    if upload_id is not None:
        return db.scalar(query.where(Upload.id == upload_id))
    if conversation_id is not None:
        found = db.scalar(
            query.where(Upload.conversation_id == conversation_id).order_by(Upload.id.desc())
        )
        if found is not None:
            return found
    return db.scalar(query.order_by(Upload.id.desc()))
