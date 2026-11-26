"""Image projects: validating picked files, the page folder, the image page
source, and the import job end to end."""

from __future__ import annotations

import re

import pytest
from conftest import PAGE_TEXT, FakeEngine, render_text_image
from PIL import Image

from rewriteocr.core import image_import, page_source
from rewriteocr.core.image_import import (
    ImageImportError,
    copy_pages,
    inspect_images,
    project_slug,
    sequence_hash,
)
from rewriteocr.core.page_source import ImageSequenceSource, open_source
from rewriteocr.core.sidecar import SidecarDB, image_source_dir
from rewriteocr.core.triage import classify_page
from rewriteocr.jobs.control import JobControl
from rewriteocr.jobs.definitions import DiscardSidecarJob, OpenImagesJob
from rewriteocr.pipeline.engine_factory import EngineSet
from rewriteocr.pipeline.extract import ExtractOptions, NullReporter, extract_document

EXIF_ORIENTATION = 0x0112
RED, BLUE, WHITE = (255, 0, 0), (0, 0, 255), (255, 255, 255)


def _photo(path, size=(400, 200), color=WHITE, **save_kwargs):
    Image.new("RGB", size, color).save(path, **save_kwargs)
    return path


@pytest.fixture
def photos(tmp_path):
    first = tmp_path / "IMG_0001.jpg"
    render_text_image(["First page"], size=(600, 800)).save(first)
    second = _photo(tmp_path / "IMG_0002.png", color=BLUE)
    return [first, second]


# -- identity ---------------------------------------------------------------


def test_project_identity_is_the_images_and_their_order(photos):
    forward = sequence_hash(inspect_images(photos))
    assert forward == sequence_hash(inspect_images(photos))
    assert forward != sequence_hash(inspect_images(photos[::-1]))
    assert re.fullmatch(r"[0-9a-f]{64}", forward)


@pytest.mark.parametrize(
    "name, slug",
    [
        ("Grandma's letters 1962", "Grandma-s-letters-1962"),
        ("../../etc/passwd", "etc-passwd"),
        ("C:\\Users\\x\\..\\y", "C-Users-x-y"),
        ("", "images"),
        ("///", "images"),
        ("a" * 200, "a" * 60),
    ],
)
def test_project_name_cannot_steer_a_path(name, slug):
    assert project_slug(name) == slug


# -- validation -------------------------------------------------------------


def test_stored_extension_comes_from_the_decoded_format_not_the_name(tmp_path):
    disguised = tmp_path / "really-a-png.jpg"
    Image.new("RGB", (10, 10)).save(disguised, format="PNG")
    assert inspect_images([disguised])[0].suffix == ".png"


def test_file_that_is_not_an_image_is_refused_by_name(tmp_path):
    fake = tmp_path / "notes.jpg"
    fake.write_text("just text")
    with pytest.raises(ImageImportError, match="notes.jpg"):
        inspect_images([fake])


def test_format_outside_the_allowlist_is_refused_even_if_decodable(tmp_path):
    gif = tmp_path / "anim.jpg"
    Image.new("P", (10, 10)).save(gif, format="GIF")
    with pytest.raises(ImageImportError, match="anim.jpg"):
        inspect_images([gif])


def test_oversize_file_is_refused_before_decoding(photos, monkeypatch):
    monkeypatch.setattr(image_import, "MAX_IMAGE_FILE_BYTES", 100)
    with pytest.raises(ImageImportError, match="file size limit"):
        inspect_images(photos)


def test_image_over_the_pixel_cap_is_refused(photos, monkeypatch):
    monkeypatch.setattr(page_source, "MAX_IMAGE_PIXELS", 400 * 200 - 1)
    with pytest.raises(ImageImportError, match="IMG_0001.jpg"):
        inspect_images(photos)


def test_too_many_images_are_refused(photos, monkeypatch):
    monkeypatch.setattr(image_import, "MAX_IMAGE_PAGES", 1)
    with pytest.raises(ImageImportError, match="limit is 1"):
        inspect_images(photos)


def test_multi_page_tiff_is_refused(tmp_path):
    tiff = tmp_path / "scan.tif"
    frames = [Image.new("RGB", (10, 10)), Image.new("RGB", (10, 10))]
    frames[0].save(tiff, save_all=True, append_images=frames[1:])
    with pytest.raises(ImageImportError, match="holds 2 images"):
        inspect_images([tiff])


def test_empty_selection_is_refused():
    with pytest.raises(ImageImportError):
        inspect_images([])


# -- the page folder --------------------------------------------------------


def test_pages_are_stored_under_generated_names_in_order(photos, tmp_path):
    dest = tmp_path / "proj_source"
    copy_pages(inspect_images(photos), dest)
    assert sorted(p.name for p in dest.iterdir()) == ["p0001.jpg", "p0002.png"]
    assert (dest / "p0002.png").read_bytes() == photos[1].read_bytes()


def test_failed_copy_leaves_no_page_folder_behind(photos, tmp_path):
    images = inspect_images(photos)
    photos[1].unlink()
    dest = tmp_path / "proj_source"
    with pytest.raises(OSError):
        copy_pages(images, dest)
    assert list(tmp_path.glob("proj_source*")) == []


# -- the image page source --------------------------------------------------


def _source(tmp_path, *photo_paths) -> ImageSequenceSource:
    dest = tmp_path / "pages"
    copy_pages(inspect_images(list(photo_paths)), dest)
    return ImageSequenceSource(dest)


def test_page_is_eleven_inches_on_its_longest_edge(tmp_path):
    source = _source(tmp_path, _photo(tmp_path / "a.png", size=(400, 200)))
    assert source.page_size_pt(0) == (792.0, 396.0)


def test_render_scales_to_the_dpi_but_never_above_the_stored_pixels(tmp_path):
    source = _source(tmp_path, _photo(tmp_path / "a.png", size=(4400, 2200)))
    assert source.render_page(0, dpi=100).size == (1100, 550)
    assert source.render_page(0, dpi=72).size == (792, 396)
    assert source.render_page(0, dpi=1200).size == (4400, 2200)
    assert source.render_page(0, dpi=100, grayscale=True).mode == "L"


def test_exif_orientation_is_applied_to_size_and_pixels(tmp_path):
    # Stored landscape with a red left half; orientation 6 says "rotate 90
    # degrees clockwise to view", which puts red on top.
    stored = Image.new("RGB", (400, 200), BLUE)
    stored.paste(RED, (0, 0, 200, 200))
    exif = Image.Exif()
    exif[EXIF_ORIENTATION] = 6
    path = tmp_path / "rotated.png"
    stored.save(path, exif=exif)
    source = _source(tmp_path, path)
    assert source.page_size_pt(0) == (396.0, 792.0)
    page = source.render_page(0, dpi=1200)
    assert page.size == (200, 400)
    assert page.getpixel((100, 50)) == RED and page.getpixel((100, 350)) == BLUE


def test_rotation_override_turns_the_page_clockwise(tmp_path):
    stored = Image.new("RGB", (400, 200), BLUE)
    stored.paste(RED, (0, 0, 200, 200))  # red on the left
    path = tmp_path / "a.png"
    stored.save(path)
    page = _source(tmp_path, path).render_page(0, dpi=1200, rotation=90)
    assert page.size == (200, 400)
    assert page.getpixel((100, 50)) == RED  # left edge is now the top


def test_transparent_pixels_render_as_white_paper(tmp_path):
    path = tmp_path / "clear.png"
    Image.new("RGBA", (40, 20), (0, 0, 0, 0)).save(path)
    page = _source(tmp_path, path).render_page(0, dpi=1200)
    assert page.getpixel((5, 5)) == WHITE


def test_image_page_has_no_text_layer_and_triages_as_scanned(photos, tmp_path):
    source = _source(tmp_path, *photos)
    assert source.page_count == 2
    assert source.page_text(0) == "" and source.page_glyphs(0) == []
    assert classify_page(source, 0).classification == "scanned"


def test_open_source_picks_the_kind_from_the_path(photos, tmp_path, born_digital_pdf):
    dest = tmp_path / "pages"
    copy_pages(inspect_images(photos), dest)
    with open_source(dest) as images, open_source(born_digital_pdf) as pdf:
        assert isinstance(images, ImageSequenceSource)
        assert pdf.page_text(0)


# -- the import job ---------------------------------------------------------


def test_import_creates_a_scanned_project_that_extracts(photos):
    result = OpenImagesJob(photos, "Letters").run(NullReporter())
    source_dir = image_source_dir(result.sidecar_path)
    assert not result.resumed and result.page_count == 2
    assert result.counts["scanned"] == 2
    assert result.sidecar_path.name.startswith("Letters-")

    with SidecarDB(result.sidecar_path) as db:
        info = db.project_info()
        assert (info.source_kind, info.source_filename) == ("images", "Letters")
        stats = extract_document(
            source_dir, db, ExtractOptions(), JobControl(), NullReporter(),
            engines=EngineSet(primary=FakeEngine()),
        )
        assert stats.pages_done == 2
        assert db.get_page(1).extracted_text == PAGE_TEXT


def test_same_images_resume_the_project_whatever_it_is_named(photos):
    first = OpenImagesJob(photos, "Letters").run(NullReporter())
    again = OpenImagesJob(photos, "Something else").run(NullReporter())
    assert again.resumed and again.sidecar_path == first.sidecar_path


def test_reordered_images_are_a_different_project(photos):
    first = OpenImagesJob(photos, "Letters").run(NullReporter())
    other = OpenImagesJob(photos[::-1], "Letters").run(NullReporter())
    assert not other.resumed and other.sidecar_path != first.sidecar_path


def test_lost_page_folder_is_restored_on_reimport(photos):
    import shutil

    first = OpenImagesJob(photos, "Letters").run(NullReporter())
    shutil.rmtree(image_source_dir(first.sidecar_path))
    again = OpenImagesJob(photos, "Letters").run(NullReporter())
    assert again.resumed and again.sidecar_path == first.sidecar_path
    assert len(list(image_source_dir(first.sidecar_path).iterdir())) == 2


def test_discarding_an_image_project_removes_its_pages(photos):
    result = OpenImagesJob(photos, "Letters").run(NullReporter())
    DiscardSidecarJob(result.sidecar_path).run(NullReporter())
    assert not result.sidecar_path.exists()
    assert not image_source_dir(result.sidecar_path).exists()


def test_rejected_import_creates_no_project(photos, tmp_path):
    bad = tmp_path / "notes.jpg"
    bad.write_text("just text")
    with pytest.raises(ImageImportError):
        OpenImagesJob([*photos, bad], "Letters").run(NullReporter())
    from rewriteocr.config import projects_dir

    assert list(projects_dir().iterdir()) == []
