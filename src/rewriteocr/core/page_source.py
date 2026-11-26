"""What a project's pages come from: a PDF, or a directory of images.

The pipeline and the UI read pages through the PageSource protocol and open
one with open_source, so neither knows which kind it has.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps

from rewriteocr.core.pdf_io import GlyphBox, PdfDocument, PdfPageDamagedError

# Decoders an image page may use. Image.open tries only these, so a file
# renamed to .jpg cannot reach any other parser.
IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "TIFF": ".tif"}
# An image has no physical size worth trusting (phone photos claim 72 DPI),
# so a page is defined as this long on its longest edge. Rendering at N DPI
# then yields the same pixel size whatever the camera resolution.
IMAGE_PAGE_LONG_EDGE_IN = 11.0
# Above this a file is refused, not decoded. Sized for a 200-megapixel phone
# sensor; Pillow's own bomb check is aligned to it below.
MAX_IMAGE_PIXELS = 256_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_CLOCKWISE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


class PageSource(Protocol):
    """The page-level reads shared by PdfDocument and ImageSequenceSource.
    Boxes are normalized to the page with a top-left origin."""

    @property
    def page_count(self) -> int: ...

    def page_size_pt(self, index: int) -> tuple[float, float]: ...

    def page_text(self, index: int) -> str: ...

    def page_glyphs(self, index: int) -> list[GlyphBox]: ...

    def page_image_boxes(self, index: int) -> list[tuple[float, float, float, float]]: ...

    def render_page(
        self, index: int, dpi: float, rotation: int = 0, grayscale: bool = False
    ) -> Image.Image: ...

    def close(self) -> None: ...

    def __enter__(self) -> PageSource: ...

    def __exit__(self, *exc_info) -> None: ...


def open_image(path: Path) -> Image.Image:
    """Open one page image with only the allowed decoders, refusing anything
    over the pixel cap before a single pixel is decoded."""
    try:
        image = Image.open(path, formats=list(IMAGE_FORMATS))
    except (OSError, Image.DecompressionBombError) as exc:
        raise PdfPageDamagedError(f"{path.name} is not a readable image.") from exc
    if image.width * image.height > MAX_IMAGE_PIXELS:
        image.close()
        raise PdfPageDamagedError(f"{path.name} is larger than the image size limit.")
    return image


def _upright_size(image: Image.Image) -> tuple[int, int]:
    """Pixel size once the EXIF orientation is applied."""
    orientation = image.getexif().get(0x0112, 1)
    return (image.height, image.width) if orientation in (5, 6, 7, 8) else image.size


def _on_white(image: Image.Image) -> Image.Image:
    """Transparent pixels become paper, not the black a plain convert gives."""
    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image
    rgba = image.convert("RGBA")
    return Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)


class ImageSequenceSource:
    """A directory of page images, in file-name order. Pages have no text
    layer, so triage classifies every one as scanned."""

    def __init__(self, directory: str | Path) -> None:
        self.path = Path(directory)
        self._files = sorted(
            p for p in self.path.iterdir() if p.suffix.lower() in IMAGE_FORMATS.values()
        )

    @property
    def page_count(self) -> int:
        return len(self._files)

    def close(self) -> None:
        pass

    def __enter__(self) -> ImageSequenceSource:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _points_per_pixel(self, size: tuple[int, int]) -> float:
        return IMAGE_PAGE_LONG_EDGE_IN * 72.0 / max(size)

    def page_size_pt(self, index: int) -> tuple[float, float]:
        with open_image(self._files[index]) as image:
            width, height = _upright_size(image)
        scale = self._points_per_pixel((width, height))
        return width * scale, height * scale

    def page_text(self, index: int) -> str:
        return ""

    def page_glyphs(self, index: int) -> list[GlyphBox]:
        return []

    def page_image_boxes(self, index: int) -> list[tuple[float, float, float, float]]:
        return []

    def render_page(
        self, index: int, dpi: float, rotation: int = 0, grayscale: bool = False
    ) -> Image.Image:
        """The page at `dpi`, never larger than the stored image. `rotation`
        is the user's clockwise override, as for a PDF page."""
        with open_image(self._files[index]) as stored:
            width, height = _upright_size(stored)
            scale = min(1.0, dpi / 72.0 * self._points_per_pixel((width, height)))
            target = (max(1, round(width * scale)), max(1, round(height * scale)))
            # JPEG can decode straight to a smaller size, which keeps a
            # 200-megapixel photo from being fully expanded for a thumbnail.
            stored_target = target if stored.size == (width, height) else target[::-1]
            stored.draft("L" if grayscale else "RGB", stored_target)
            try:
                image = _on_white(ImageOps.exif_transpose(stored))
                image = image.convert("L" if grayscale else "RGB")
            except OSError as exc:
                raise PdfPageDamagedError(
                    f"{self._files[index].name} could not be decoded."
                ) from exc
        if image.size != target:
            image = image.resize(target, Image.Resampling.LANCZOS)
        if rotation in _CLOCKWISE:
            image = image.transpose(_CLOCKWISE[rotation])
        return image


def open_source(path: str | Path, password: str | None = None) -> PageSource:
    """A directory is an image project's page folder; anything else is a PDF."""
    path = Path(path)
    if path.is_dir():
        return ImageSequenceSource(path)
    return PdfDocument(path, password=password)
