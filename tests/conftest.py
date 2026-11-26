"""Shared fixtures: programmatic PDF factories (reportlab, dev-only dep) and
an isolated app data directory for every non-integration test."""

from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import keyring
import keyring.backends.fail
import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from rewriteocr.core.models import Capabilities, PageResult, RegionResult


@pytest.fixture(autouse=True)
def _isolated_app_data(request, tmp_path, monkeypatch):
    """Point the app data dir at a temp dir so tests never touch the real
    settings, models, or profiles. Integration tests need the real model
    store, so they opt out via their marker."""
    if request.node.get_closest_marker("integration"):
        yield
        return
    monkeypatch.setenv("REWRITEOCR_DATA_DIR", str(tmp_path / "appdata"))
    # No test may read or write the developer's real credential store. With
    # no backend, the app falls back to its in-memory key store.
    previous = keyring.get_keyring()
    keyring.set_keyring(keyring.backends.fail.Keyring())
    yield
    keyring.set_keyring(previous)


PAGE_W, PAGE_H = LETTER  # 612 x 792 pt


def _paragraph(c: canvas.Canvas, x: float, y: float, lines: list[str], size: int = 11):
    text = c.beginText(x, y)
    text.setFont("Helvetica", size)
    for ln in lines:
        text.textLine(ln)
    c.drawText(text)


def make_born_digital_pdf(path: Path, n_pages: int = 6) -> Path:
    """Text pages with a running header, page numbers, and a hyphenated
    word crossing the page 1 to page 2 boundary."""
    c = canvas.Canvas(str(path), pagesize=LETTER)
    for i in range(n_pages):
        # Drawing order defines the text layer's content order: running
        # header first, page number last, so the stitching heuristics can
        # see them in the first and last line slots.
        c.setFont("Helvetica", 9)
        c.drawString(72, PAGE_H - 40, "A History of Fixtures")
        body = [
            f"This is the body text of page {i + 1}. It contains several",
            "sentences of ordinary prose so that triage sees a healthy",
            "text layer with plausible words and coverage.",
        ]
        if i == 0:
            body.append("The final word of this page is hyphen-")
        if i == 1:
            # Continuation must open the page body for the rejoin heuristic.
            _paragraph(c, 72, PAGE_H - 140,
                       ["ated across the page boundary for stitching tests."])
            c.setFont("Helvetica-Bold", 16)
            c.drawString(72, PAGE_H - 180, f"Chapter {i + 1}")
            _paragraph(c, 72, PAGE_H - 220, body)
        else:
            c.setFont("Helvetica-Bold", 16)
            c.drawString(72, PAGE_H - 100, f"Chapter {i + 1}")
            _paragraph(c, 72, PAGE_H - 140, body)
        c.setFont("Helvetica", 9)
        c.drawRightString(PAGE_W - 72, 40, str(i + 1))
        c.showPage()
    c.save()
    return path


def render_text_image(lines: list[str], size: tuple[int, int] = (1275, 1650)) -> Image.Image:
    img = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=32)
    y = 120
    for ln in lines:
        draw.text((100, y), ln, fill="black", font=font)
        y += 56
    return img


def make_scanned_pdf(path: Path, n_pages: int = 3) -> Path:
    """Image-only pages: no text layer at all."""
    c = canvas.Canvas(str(path), pagesize=LETTER)
    for i in range(n_pages):
        img = render_text_image(
            [
                f"Scanned Page {i + 1}",
                "The quick brown fox jumps over the lazy dog.",
                "Pack my box with five dozen liquor jugs.",
            ]
        )
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        c.drawImage(ImageReader(buf), 0, 0, width=PAGE_W, height=PAGE_H)
        c.showPage()
    c.save()
    return path


def make_mixed_pdf(path: Path) -> Path:
    """One page: text in the top half, a large untexted image in the bottom."""
    c = canvas.Canvas(str(path), pagesize=LETTER)
    _paragraph(
        c,
        72,
        PAGE_H - 100,
        [
            "This mixed page has a born-digital paragraph up here with",
            "enough words to pass the text sanity checks comfortably,",
            "followed by a pasted scan below with no text layer of its own.",
        ],
    )
    img = render_text_image(["Pasted scan content"], size=(1000, 900))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    c.drawImage(ImageReader(buf), 36, 36, width=PAGE_W - 72, height=PAGE_H * 0.55)
    c.showPage()
    c.save()
    return path


def make_garbage_text_pdf(path: Path) -> Path:
    """A page whose text layer is junk from a prior bad OCR pass."""
    c = canvas.Canvas(str(path), pagesize=LETTER)
    junk = ["¶¤¨ˆ˜%%%%±µ !!!! ~~~~ ;;;; ::::" * 3] * 12
    _paragraph(c, 72, PAGE_H - 100, junk)
    c.showPage()
    c.save()
    return path


# Screenplay column positions in inches from the paper edge. A real script
# puts action at the left margin, dialogue an inch in, the parenthetical
# half an inch beyond that, the character cue about two inches in, and the
# transition out to the right.
SCREENPLAY_COLUMNS = {
    "scene_heading": 1.5,
    "action": 1.5,
    "dialogue": 2.5,
    "parenthetical": 3.0,
    "character": 3.7,
    "transition": 5.5,
}

# (element type, text) in printed order. ASCII only: scripts/check_dashes.py
# fails the build on an em dash and screenplay dialogue is full of them.
SCREENPLAY_LINES: list[tuple[str, str]] = [
    ("action", "FADE IN:"),
    ("scene_heading", "INT. KITCHEN - DAY"),
    ("action", "MARLOWE stands at the window. THE DOOR SLAMS."),
    ("character", "MARLOWE"),
    ("parenthetical", "(quietly)"),
    ("dialogue", "You should not have come here."),
    ("action", "He turns away from the glass."),
    ("character", "TERRY (V.O.)"),
    ("dialogue", "I never did have much of a choice."),
    ("transition", "CUT TO:"),
]


def make_screenplay_pdf(path: Path, left_margin_in: float = 0.0) -> Path:
    """A born-digital screenplay laid out at real column positions, so the
    indent oracle has genuine geometry to recover.

    `left_margin_in` shifts every column right, which is how a script that
    was printed or scanned off-centre arrives. The classifier measures
    offsets from the document's own action margin, so it must still classify.
    """
    c = canvas.Canvas(str(path), pagesize=LETTER)
    y = PAGE_H - 100
    c.setFont("Courier", 12)
    for kind, text in SCREENPLAY_LINES:
        x = (SCREENPLAY_COLUMNS[kind] + left_margin_in) * 72
        c.drawString(x, y, text)
        # A blank line between elements, none inside a speech.
        y -= 14 if kind in ("character", "parenthetical") else 28
    c.showPage()
    c.save()
    return path


@pytest.fixture
def screenplay_pdf(tmp_path):
    return make_screenplay_pdf(tmp_path / "screenplay.pdf")


@pytest.fixture
def born_digital_pdf(tmp_path):
    return make_born_digital_pdf(tmp_path / "born.pdf")


@pytest.fixture
def scanned_pdf(tmp_path):
    return make_scanned_pdf(tmp_path / "scanned.pdf")


@pytest.fixture
def mixed_pdf(tmp_path):
    return make_mixed_pdf(tmp_path / "mixed.pdf")


@pytest.fixture
def garbage_text_pdf(tmp_path):
    return make_garbage_text_pdf(tmp_path / "garbage.pdf")


PAGE_TEXT = "The quick brown fox jumps over the lazy dog, twice, for good measure."


class FakeEngine:
    """Returns scripted text and records every image it was shown."""

    def __init__(
        self,
        engine_id: str = "fake",
        min_region_lines: int = 0,
        model: tuple[str, str] | None = None,
    ) -> None:
        self.engine_id = engine_id
        self.min_region_lines = min_region_lines
        self.model = model or (None, None)
        self.page_images = []
        self.region_calls = []  # (kind, image)
        self.failures: list[Exception] = []  # raised in order, one per call
        self.lines_in_any_region = 5

    def capabilities(self) -> Capabilities:
        return Capabilities(
            region_conditioned=True,
            layout_detection=False,
            bbox_output=False,
            min_region_lines=self.min_region_lines,
            output_format="markdown",
        )

    def _maybe_fail(self) -> None:
        if self.failures:
            raise self.failures.pop(0)

    def extract_page(self, image, hints) -> PageResult:
        self._maybe_fail()
        self.page_images.append(image)
        return PageResult(
            PAGE_TEXT, self.engine_id, model_id=self.model[0], model_revision=self.model[1]
        )

    def extract_region(self, image, hints) -> RegionResult:
        self._maybe_fail()
        self.region_calls.append((hints.kind, image))
        text = f"{self.engine_id} region {len(self.region_calls)}"
        return RegionResult(
            text, self.engine_id, model_id=self.model[0], model_revision=self.model[1]
        )

    def count_lines_in_region(self, image, x0, y0, x1, y1) -> int:
        return self.lines_in_any_region


class StubProvider:
    """A local HTTP server that replays scripted responses and records what
    it was sent."""

    def __init__(self) -> None:
        self.requests: list[SimpleNamespace] = []
        self.replies: list[tuple[int, dict[str, str], bytes]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self):
                length = int(self.headers.get("Content-Length", 0))
                stub.requests.append(
                    SimpleNamespace(
                        path=self.path,
                        headers={k.lower(): v for k, v in self.headers.items()},
                        body=json.loads(self.rfile.read(length) or b"null"),
                    )
                )
                status, headers, body = stub.replies.pop(0)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET = _serve

            def log_message(self, *args):
                pass

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self._httpd.server_port}"

    def reply(self, status: int, body, headers: dict[str, str] | None = None) -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.replies.append((status, headers or {}, raw))

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
