"""Making the placeholder image's files (design: Placeholder image; decided December 16, 2026, D329 to D333, MON-81).

An image an admin uploads is accepted only as a JPEG or a PNG, judged by its first bytes and by decoding it, never by
its name or declared type. Serena keeps and serves only a copy it encodes itself, turned upright, in sRGB and without
the file's metadata (where and with what a photo was taken), so nothing else in the uploaded file is ever published.

The sizes are made as CollectionSpace makes them today: the longest side at most so many pixels, never enlarged, a
JPEG. They're also made, from the original, for a Blob that CollectionSpace has no such derivative of: PAHMA's older
images, its placeholder among them, have no Small or FullHD (D333)."""
from __future__ import annotations

from dataclasses import dataclass

import pyvips

MB = 1024 * 1024
UPLOAD_MAX_MB = 20
MAX_SIDE = 8000  # pixels: a small file can hold a picture that takes gigabytes to decode
# The longest side of each derivative, in pixels, as CollectionSpace makes them (measured on PAHMA QA, December 16,
# 2026). OriginalJpeg is the original's own size.
LONGEST_SIDE = {"Thumbnail": 100, "Small": 560, "Medium": 1000, "FullHD": 1920}
FULL_SIZE = 10_000_000  # libvips's largest coordinate: "at most this" leaves the size as it is
JPEG, PNG = "image/jpeg", "image/png"
QUALITY = 90
WHITE = [255, 255, 255]


class NotUsable(Exception):
    """Why an uploaded file can't be the placeholder image, in words for the admin."""


@dataclass(frozen=True)
class Kept:
    content_type: str
    width: int
    height: int


def type_of(path: str) -> str | None:
    """JPEG or PNG, by the file's first bytes."""
    with open(path, "rb") as file:
        head = file.read(8)
    if head.startswith(b"\xff\xd8\xff"):
        return JPEG
    return PNG if head == b"\x89PNG\r\n\x1a\n" else None


def upright_srgb(path: str, longest: int = FULL_SIZE) -> pyvips.Image:
    """The picture decoded, turned upright, in 8-bit sRGB, its longest side at most `longest` pixels."""
    image = pyvips.Image.thumbnail(path, longest, height=longest, size="down", output_profile="srgb", fail_on="error")
    return image.colourspace("srgb")


def _save(image: pyvips.Image, out: str, content_type: str) -> None:
    if content_type == PNG:
        image.pngsave(out, keep="none")
        return
    if image.hasalpha():
        image = image.flatten(background=WHITE)
    image.jpegsave(out, Q=QUALITY, optimize_coding=True, keep="none")


def keep_copy(path: str, out: str) -> Kept:
    """Checks an uploaded file and writes Serena's own copy of it to `out`, in the same format. Raises NotUsable."""
    content_type = type_of(path)
    if content_type is None:
        raise NotUsable("This file isn't a JPEG or a PNG image.")
    try:
        # Only the loader for that format, so no other of libvips's is ever given an uploaded file.
        load = pyvips.Image.jpegload if content_type == JPEG else pyvips.Image.pngload
        header = load(path)
        if max(header.width, header.height) > MAX_SIDE:
            raise NotUsable(f"This image is {header.width:,} by {header.height:,} pixels: at most {MAX_SIDE:,} on a "
                            "side.")
        image = upright_srgb(path)
        _save(image, out, content_type)
    except pyvips.Error as error:
        raise NotUsable("This image can't be read: the file may be damaged.") from error
    return Kept(content_type, image.width, image.height)


def make_size(path: str, out: str, derivative: str) -> str:
    """Writes one size of an image to `out`, and returns its content type. Raises pyvips.Error if it won't decode."""
    _save(upright_srgb(path, LONGEST_SIDE.get(derivative, FULL_SIZE)), out, JPEG)
    return JPEG
