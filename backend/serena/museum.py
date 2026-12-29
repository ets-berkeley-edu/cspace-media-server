"""Per-museum configuration (design: URLs, Kinds, Servability, Records), one YAML file per museum in museums/.

A museum's settings here are starting values: an admin's value in the Settings table overrides them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .csid import is_csid
from .watermark import Watermark

# The derivatives CollectionSpace makes (design: CollectionSpace and ETL facts), in size order.
DERIVATIVES = ("Thumbnail", "Small", "Medium", "FullHD", "OriginalJpeg")
# The kinds Serena serves (design: Kinds). video is in the servable list but not served yet; audio is served since
# December 7, 2026 (MON-60).
SERVED_KINDS = ("image", "card", "3D", "pdf", "audio")
Kind = Literal["image", "card", "3D", "pdf", "audio"]

_DEADLINE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
# The bounds of each size limit, in MB (D88): the admin app shows them and checks a value against them too (D219).
SIZE_LIMIT_MB = (1, 2048)
# How long a museum's audit log is kept, in days: 90 days, or 6, 12, 18, 24 or 36 months (decided October 12, 2026,
# D97).
AUDIT_RETENTION_DAYS = (90, 183, 365, 548, 730, 1095)


class UploadedImage(BaseModel):
    """An image an admin uploaded for the museum's placeholder image (D329, D331, D332): the file as it was sent, for
    the Settings page and the audit log, and the re-encoded copy Serena keeps of it (placeholder/<kept_sha256>)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    file_name: str = Field(min_length=1, max_length=120)
    content_type: Literal["image/jpeg", "image/png"]
    bytes: int = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    kept_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    uploaded_at: str

    @property
    def kept_key(self) -> str:
        return f"placeholder/{self.kept_sha256}"


@dataclass(frozen=True)
class PlaceholderSource:
    """Where the museum's placeholder image comes from (D329): a Media record's file, a Blob's, or an uploaded image."""
    kind: Literal["media", "blob", "upload"]
    csid: str | None = None  # the Media or Blob CSID
    upload: UploadedImage | None = None

    def words(self) -> str:
        """As Media look up and the audit log name it."""
        if self.upload is not None:
            return f"uploaded image {self.upload.file_name}"
        return f"{'Media' if self.kind == 'media' else 'Blob'} CSID {self.csid}"


class StartingSettings(BaseModel):
    """Starting values of the settings admins change in the admin app (design: Records, Settings). The bounds keep a
    typo from breaking the daily refresh (decided October 12, 2026, D88); an admin's value is checked against them
    too."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    watchdog_deadline: str = Field(description="HH:MM, Pacific time")
    etl_poll_interval_seconds: int = Field(ge=5, le=300)
    etl_step_timeout_seconds: int = Field(ge=60, le=7200)
    delta_threshold_percent: float = Field(ge=0.1, le=100)
    size_limit_mb: dict[Kind, int]
    audit_retention_days: int = 90
    # The Media record whose files Serena serves as the museum's placeholder image (decided October 14, 2026, D166 to
    # D172). None: Serena's generic "Image restricted" picture.
    placeholder_media_csid: str | None = None
    # That record's identification number, read from CollectionSpace when the setting is saved, so the Settings page
    # never waits for CollectionSpace. Not a setting admins change.
    placeholder_identification_number: str | None = Field(default=None, max_length=200)
    # Or, instead of a Media record, a Blob, or an image an admin uploaded (decided December 16, 2026, D329, MON-81): at
    # most one of the three. The Blob here may differ from the museum's placeholder_blob_csid, the one the ETL lists.
    placeholder_source_blob_csid: str | None = None
    placeholder_upload: UploadedImage | None = None

    @field_validator("watchdog_deadline")
    @classmethod
    def _deadline(cls, value: str) -> str:
        if not _DEADLINE.fullmatch(value):
            raise ValueError("watchdog_deadline must be HH:MM (24-hour, Pacific time)")
        return value

    @field_validator("size_limit_mb")
    @classmethod
    def _limits(cls, limits: dict[str, int]) -> dict[str, int]:
        missing = [kind for kind in SERVED_KINDS if kind not in limits]
        if missing:
            raise ValueError(f"size_limit_mb needs a limit for {', '.join(missing)}")
        if any(not SIZE_LIMIT_MB[0] <= limit <= SIZE_LIMIT_MB[1] for limit in limits.values()):
            raise ValueError("size limits must be 1 to 2,048 MB")
        return limits

    @field_validator("placeholder_media_csid", "placeholder_source_blob_csid")
    @classmethod
    def _placeholder(cls, value: str | None) -> str | None:
        if value is not None and not is_csid(value):
            raise ValueError("the placeholder image's CSID isn't a CSID")
        return value

    @model_validator(mode="after")
    def _one_placeholder(self) -> StartingSettings:
        if sum(v is not None for v in (self.placeholder_media_csid, self.placeholder_source_blob_csid,
                                       self.placeholder_upload)) > 1:
            raise ValueError("the placeholder image has one source")
        return self

    @property
    def placeholder(self) -> PlaceholderSource | None:
        """Where the placeholder image comes from; None: Serena's generic picture (D168)."""
        if self.placeholder_media_csid is not None:
            return PlaceholderSource("media", self.placeholder_media_csid)
        if self.placeholder_source_blob_csid is not None:
            return PlaceholderSource("blob", self.placeholder_source_blob_csid)
        if self.placeholder_upload is not None:
            return PlaceholderSource("upload", upload=self.placeholder_upload)
        return None

    @field_validator("audit_retention_days")
    @classmethod
    def _retention(cls, days: int) -> int:
        if days not in AUDIT_RETENTION_DAYS:
            raise ValueError(f"audit_retention_days must be one of {', '.join(map(str, AUDIT_RETENTION_DAYS))}")
        return days


class LookupField(BaseModel):
    """A Media record field Media look up shows beside Serena's records (decided October 13, 2026, D140): the
    record's part (for example media_common) and the field's element name in it. Serena shows the value; it never
    decides anything from it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    part: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    field: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=60)


class Museum(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    name: str
    derivatives: tuple[str, ...]
    # Whether the original file (…/blobs/<CSID>/content) is served for images and cards.
    original: bool
    # The Blob the ETL lists in place of a non-public image (design: Placeholder image). Only museums whose ETL
    # uses one have it.
    placeholder_blob_csid: str | None = None
    # The museum's watermark and the sizes that get it (design: Watermarks); None: it doesn't watermark. Serena never
    # stores or serves an unwatermarked copy of a size the museum watermarks.
    watermark: Watermark | None = None
    # The kinds whose restricted files are served with a portal's signed link (design: Restricted files). Its keys
    # are a Secrets Manager secret, named in SERENA_SIGNING_KEY_SECRET_IDS.
    signed_access_kinds: tuple[Kind, ...] = ()
    # The CollectionSpace role (its display name) that marks a Serena admin in this museum (design: Admin web app).
    # It carries no permissions in CollectionSpace; the museum's administrators give it to the team.
    admin_role: str = Field(default="Serena_Admin", pattern=r"^[A-Za-z0-9_ ]{1,64}$")
    # The Media record fields Media look up shows from CollectionSpace (D140); none if empty.
    lookup_fields: tuple[LookupField, ...] = ()
    settings: StartingSettings

    @field_validator("derivatives")
    @classmethod
    def _derivatives(cls, names: tuple[str, ...]) -> tuple[str, ...]:
        if not names:
            raise ValueError("a museum serves at least one derivative")
        unknown = [name for name in names if name not in DERIVATIVES]
        if unknown:
            raise ValueError(f"unknown derivatives: {', '.join(unknown)}")
        if len(set(names)) != len(names):
            raise ValueError("a derivative is listed twice")
        return names

    @field_validator("placeholder_blob_csid")
    @classmethod
    def _csid(cls, value: str | None) -> str | None:
        if value is not None and not is_csid(value):
            raise ValueError("placeholder_blob_csid isn't a CSID")
        return value

    @model_validator(mode="after")
    def _key_is_file_name(self) -> Museum:
        if not re.fullmatch(r"[a-z]+", self.key):
            raise ValueError("a museum's key is lower-case letters")
        unknown = [size for size in self.watermark.sizes if size not in self.derivatives] if self.watermark else []
        if unknown:
            raise ValueError(f"watermarked sizes not among the museum's derivatives: {', '.join(unknown)}")
        if len(set(self.signed_access_kinds)) != len(self.signed_access_kinds):
            raise ValueError("a kind is listed twice in signed_access_kinds")
        return self

    def watermark_of(self, derivative: str | None) -> Watermark | None:
        """The watermark a size gets; None: that size isn't watermarked."""
        return self.watermark if self.watermark is not None and derivative in self.watermark.sizes else None

    def copy_of(self, derivative: str | None) -> str | None:
        """The name a size's stored copy has in the cache index (design: Storage): the derivative, or for one the museum
        watermarks, the derivative and the watermark's fingerprint (D346). So a copy without the watermark, or with an
        earlier one, is never found."""
        watermark = self.watermark_of(derivative)
        return derivative if watermark is None else f"{derivative}#wm-{watermark.fingerprint}"


def available() -> list[str]:
    """The museums that have a configuration file."""
    files = resources.files("serena.museums").iterdir()
    return sorted(f.name.removesuffix(".yaml") for f in files if f.name.endswith(".yaml"))


@cache
def load(key: str) -> Museum:
    if key not in available():
        raise ValueError(f"no configuration for museum {key!r}")
    text = resources.files("serena.museums").joinpath(f"{key}.yaml").read_text(encoding="utf-8")
    museum = Museum.model_validate(yaml.safe_load(text))
    if museum.key != key:
        raise ValueError(f"museums/{key}.yaml has key {museum.key!r}")
    return museum


def load_all(tenants: dict[str, str]) -> dict[str, Museum]:
    """The configuration of each museum the deployment serves (Settings.tenants); fails on one with no file."""
    return {key: load(key) for key in sorted(tenants)}
