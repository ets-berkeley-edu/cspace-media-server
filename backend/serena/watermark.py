"""Making watermarked copies (design: Watermarks; MON-52).

A watermarked copy is made on a cache miss, from the file just fetched from CollectionSpace, and only it is stored: the
unwatermarked file never leaves the task's local disk (D346). It's found again by a fingerprint of everything that
decides how it looks, so after a change of settings the old copies are no longer found, and new ones are made.

It looks as the legacy imageserver's does: the watermark image scaled to a share of the picture's longer side and made
more transparent, in the corner the museum chose."""
from __future__ import annotations

import hashlib
import json
from functools import cache
from importlib import resources
from typing import Literal

import pyvips
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .placeholder import WHITE, upright_srgb

JPEG = "image/jpeg"
# Raise it when make() changes how a copy looks: every stored copy is then made again, when it's next asked for.
DRAWING = 1
Position = Literal["top-left", "top-right", "bottom-left", "bottom-right", "center"]


@cache
def image_bytes(name: str) -> bytes:
    """A watermark image, kept beside the museums' configurations."""
    return resources.files("serena.museums").joinpath(name).read_bytes()


@cache
def _image_sha256(name: str) -> str:
    return hashlib.sha256(image_bytes(name)).hexdigest()


class Watermark(BaseModel):
    """A museum's watermark, and the sizes that get it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    image: str = Field(pattern=r"^[A-Za-z0-9_-]+\.png$")  # a file in museums/, with transparency
    transparency: float = Field(ge=0, lt=1)  # added to the image's own: 0 leaves it as it is
    size: float = Field(gt=0, le=1)  # as a share of the picture's longer side
    position: Position
    jpeg_quality: int = Field(ge=50, le=100)
    sizes: tuple[str, ...] = Field(min_length=1)  # the derivatives that are watermarked

    @field_validator("image")
    @classmethod
    def _image(cls, name: str) -> str:
        try:
            image = pyvips.Image.new_from_buffer(image_bytes(name), "", fail_on="error")
        except (OSError, pyvips.Error) as error:
            raise ValueError(f"the watermark image {name} can't be read") from error
        if not image.hasalpha():
            raise ValueError(f"the watermark image {name} has no transparency")
        return name

    @property
    def fingerprint(self) -> str:
        """Of everything that decides how a copy looks. Not `sizes`: it decides only which are watermarked."""
        looks = {"drawing": DRAWING, "image": _image_sha256(self.image),
                 "transparency": self.transparency, "size": self.size, "position": self.position,
                 "jpeg_quality": self.jpeg_quality}
        return hashlib.sha256(json.dumps(looks, sort_keys=True).encode()).hexdigest()[:16]


def _mark(settings: Watermark, width: int, height: int) -> pyvips.Image:
    """The watermark for a picture of this size: scaled, and more transparent."""
    mark = pyvips.Image.new_from_buffer(image_bytes(settings.image), "").colourspace("srgb")
    scale = settings.size * (width / mark.width if width > height else height / mark.height)
    # Never larger than the picture, whatever its shape
    wide = max(1, min(width, round(mark.width * scale)))
    high = max(1, min(height, round(mark.height * scale)))
    mark = mark.thumbnail_image(wide, height=high, size="force")
    # Taken away from the alpha, not multiplied, as ImageMagick does it in the legacy imageserver
    alpha = (mark[-1] - 255 * settings.transparency).cast("uchar")
    return mark[0:3].bandjoin(alpha).copy(interpretation="srgb")


def make(path: str, out: str, settings: Watermark) -> str:
    """Writes the watermarked copy of the picture at `path` to `out`, a JPEG, and returns its content type. Raises
    pyvips.Error if it can't be made."""
    picture = upright_srgb(path)
    if picture.hasalpha():
        picture = picture.flatten(background=WHITE)
    mark = _mark(settings, picture.width, picture.height)
    right, bottom = picture.width - mark.width, picture.height - mark.height
    x, y = {"top-left": (0, 0), "top-right": (right, 0), "bottom-left": (0, bottom), "bottom-right": (right, bottom),
            "center": (right // 2, bottom // 2)}[settings.position]
    marked = picture.composite2(mark, "over", x=x, y=y)[0:3].cast("uchar")
    # The picture's metadata stays (its credit line, say), as in every other file Serena serves.
    # No optimize_coding: it holds the whole picture in memory, 1.1 GB for one of 80 megapixels instead of 0.2.
    marked.jpegsave(out, Q=settings.jpeg_quality, keep="all")
    return JPEG
