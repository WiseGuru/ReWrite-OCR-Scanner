"""Turn picked image files into an image project's page folder.

The files are untrusted: each is size-capped, opened with an allowlist of
decoders, and stored under a name this module generates. Nothing here uses
a picked file's own name or extension.
"""

from __future__ import annotations

import hashlib
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rewriteocr.core.page_source import IMAGE_FORMATS, open_image
from rewriteocr.core.pdf_io import PdfPageDamagedError, sha256_of_file

MAX_IMAGE_FILE_BYTES = 100 * 1024 * 1024
MAX_IMAGE_PAGES = 2000
MAX_SLUG_CHARS = 60
DEFAULT_SLUG = "images"
# Versions the hash recipe, so a later change cannot collide with this one.
_HASH_DOMAIN = "imgseq-v1\n"

_SLUG_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")


class ImageImportError(Exception):
    """A picked file cannot become a page. The message names the file."""


@dataclass(frozen=True)
class PickedImage:
    path: Path
    suffix: str  # from the decoded format, e.g. '.jpg'
    sha256: str


def project_slug(name: str) -> str:
    """The file-name part of a project the user named. Only letters, digits,
    underscore and hyphen survive, so a name can never steer a path."""
    slug = _SLUG_UNSAFE.sub("-", name).strip("-")[:MAX_SLUG_CHARS].strip("-")
    return slug or DEFAULT_SLUG


def sequence_hash(images: list[PickedImage]) -> str:
    """Identity of an image project: the same files in the same order."""
    joined = _HASH_DOMAIN + "\n".join(image.sha256 for image in images)
    return hashlib.sha256(joined.encode("ascii")).hexdigest()


def inspect_images(
    paths: list[Path], checkpoint: Callable[[], None] = lambda: None
) -> list[PickedImage]:
    """Validate every picked file and hash it. Raises on the first bad one,
    before anything is copied."""
    if not paths:
        raise ImageImportError("No images were selected.")
    if len(paths) > MAX_IMAGE_PAGES:
        raise ImageImportError(
            f"{len(paths)} images selected; the limit is {MAX_IMAGE_PAGES} per project."
        )
    picked: list[PickedImage] = []
    for path in paths:
        checkpoint()
        path = Path(path)
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise ImageImportError(f"{path.name} could not be read.") from exc
        if size > MAX_IMAGE_FILE_BYTES:
            raise ImageImportError(f"{path.name} is larger than the file size limit.")
        try:
            with open_image(path) as image:
                fmt = image.format
                frames = getattr(image, "n_frames", 1)
        except PdfPageDamagedError as exc:
            raise ImageImportError(str(exc)) from exc
        if frames != 1:
            raise ImageImportError(
                f"{path.name} holds {frames} images; multi-page files are not supported."
            )
        picked.append(PickedImage(path, IMAGE_FORMATS[fmt], sha256_of_file(path)))
    return picked


def copy_pages(images: list[PickedImage], dest_dir: Path) -> None:
    """Copy the pages into `dest_dir` as p0001.<ext>, p0002.<ext>, ... The
    folder appears complete or not at all: pages land in a sibling staging
    folder that is renamed into place once the last one is written."""
    staging = dest_dir.with_name(dest_dir.name + ".part")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        for number, image in enumerate(images, start=1):
            shutil.copyfile(image.path, staging / f"p{number:04d}{image.suffix}")
        staging.rename(dest_dir)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
