"""Settings, read from environment variables prefixed with SERENA_ (see .env.example).

No password, token or key is a setting: secrets are read from AWS Secrets Manager, never from the environment."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SERENA_", env_file=".env", extra="ignore")

    # The museums this deployment serves, each with its CollectionSpace server (without /cspace-services), from
    # SERENA_TENANTS as JSON: {"pahma": "https://..."}. Each must have a file in serena/museums/.
    tenants: dict[str, str] = {}
    # Which environment this is (for example "QA"), shown in the admin app; empty: none.
    env_label: str = ""
    # The environment's short name (for example "ucb-prod"), at the start of each alert email's subject, so whoever
    # reads it knows which environment it's from (MON-76). ASCII, as SNS subjects must be; empty: not named.
    env_name: str = ""
    # Which code this is, shown beside the environment in the admin app, so a tester sees at once what they're testing.
    # ./serena up sets it to the clone's branch and commit (for example "feature/x @ 1a2b3c4"); empty: not shown.
    build: str = ""
    # The admin app (design: Admin web app): its sessions' idle and absolute timeouts, its cookies' name prefix
    # (<prefix>_<museum>) and whether they're Secure (false only for a local stack on http), and the built app's
    # directory (None: no built app here; locally Vite's dev server serves it).
    admin_session_idle_minutes: float = 30.0
    admin_session_hours: float = 8.0
    admin_cookie_name: str = "serena_admin"
    admin_cookie_secure: bool = True
    admin_dist_dir: str | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Where the unavailable images are: <base>/<tenant>/unavailable.svg, served by CloudFront without a signature.
    # Empty (local development, tests): Serena serves them itself at /unavailable/<tenant>.svg.
    unavailable_base_url: str = ""
    aws_region: str = "us-west-2"
    # DynamoDB: every table is <table_prefix>-<name> (serena/tables.py); Terraform sets the prefix per environment.
    table_prefix: str = "serena-local"
    dynamodb_endpoint: str | None = None  # local development only (moto in the local stack)
    # Local development only: create missing tables at start-up. Allowed only with dynamodb_endpoint, so it can never
    # create tables in AWS (Terraform does that there).
    create_tables: bool = False
    # How long each task keeps a museum's settings before reading the Settings table again
    settings_cache_seconds: float = 60.0
    # The admin app's Past requests page reads what Serena served and couldn't serve from its log (design: The Requests
    # page). In AWS: the app's CloudWatch log group, queried with Logs Insights. Local development only: a file the
    # app also writes its JSON log lines to, read in place of CloudWatch. Neither: the page says the log isn't
    # available here.
    log_group: str = ""
    log_file: str | None = None
    # How long the log group keeps the app's log (Terraform's log_retention_days): the worker's daily request counts
    # (issue #96) count only the days still in it.
    log_retention_days: int = 30

    # Each museum's S3 bucket (design: Storage), from SERENA_BUCKETS as JSON: {"pahma": "..."}.
    buckets: dict[str, str] = {}
    s3_endpoint: str | None = None  # local development only
    # The ETL API (design: The ETL API). Each museum's bearer tokens are one Secrets Manager secret holding
    # {"current": ..., "previous": ...}; these are the secrets' IDs, from SERENA_ETL_TOKEN_SECRET_IDS as JSON.
    etl_token_secret_ids: dict[str, str] = {}
    secretsmanager_endpoint: str | None = None  # local development only
    secret_cache_seconds: float = 300.0  # how long each task keeps a secret before reading it again
    upload_max_mb: int = 500  # the largest servable list accepted, uncompressed
    upload_dir: str | None = None  # where uploads are written while they're checked; None: the system's temp directory
    # The worker (design: Servable list check and servability update): how often it looks for work, how often it
    # renews its claim on a step, and how old a claim may get before the step counts as interrupted and is started
    # again.
    worker_poll_seconds: float = 5.0
    worker_heartbeat_seconds: float = 30.0
    worker_heartbeat_stale_seconds: float = 300.0
    # The watchdog (design: Watchdog and alerts), in the worker: how often it checks, and the SNS topic its alerts
    # are emailed through (one per environment; the team's mailing list subscribes to it). Empty: alerts are
    # recorded and logged, not emailed (local development).
    watchdog_seconds: float = 300.0
    alert_topic_arn: str = ""
    sns_endpoint: str | None = None  # local development only

    # Delivery (design: Signed URLs): the CloudFront distribution's base URL; a file is
    # <base>/<tenant>/objects/<sha256>. The signing key is a Secrets Manager secret
    # {"key_pair_id": ..., "private_key": "<PEM>"}.
    cdn_base_url: str = ""
    cloudfront_key_secret_id: str = ""
    # Signed links for restricted files (design: Signed links): each museum that allows signed access has one Secrets
    # Manager secret {"current": {"kid": ..., "key": ...}, "previous": {...} or null}; these are the secrets' IDs,
    # from SERENA_SIGNING_KEY_SECRET_IDS as JSON. The keys are never logged.
    signing_key_secret_ids: dict[str, str] = {}
    # Staff links (design: Internal images for signed-in staff): one secret per museum and portal, in the same form,
    # never one of the above; from SERENA_STAFF_KEY_SECRET_IDS as JSON: {"pahma": {"webapps": "..."}}. A museum that
    # isn't here serves nothing to staff.
    staff_key_secret_ids: dict[str, dict[str, str]] = {}
    # How long the viewing record keeps who was sent which internal image (viewing.py; decided December 25, 2026).
    viewing_record_days: int = Field(default=90, ge=1)
    # Local development only, without CloudFront: Serena signs with a key of its own and serves the files itself at
    # /local-cdn/<tenant>/objects/<sha256>. Allowed only with dynamodb_endpoint (a local stand-in), so never in AWS.
    local_cdn: bool = False

    # CollectionSpace (design: Image fetch): each museum's read-only service account is a Secrets Manager secret
    # {"username": ..., "password": ...}; these are the secrets' IDs, from SERENA_CSPACE_SECRET_IDS as JSON. The
    # password is never stored anywhere else or logged.
    cspace_secret_ids: dict[str, str] = {}
    # A miss (design: Image fetch): where fetched files are written while they're hashed and checked (None: the
    # system's temp directory; Fargate ephemeral storage in AWS), the free space kept beyond the kind's size limit
    # before a fetch starts, and how long a failure that would repeat is remembered.
    fetch_dir: str | None = None
    fetch_free_margin_mb: int = 1024
    fetch_failure_memory_seconds: float = 600.0
    # Simultaneous calls per museum, per task: tasks times this stays within what Lyrasis agrees to.
    cspace_concurrency: int = 4
    cspace_connect_timeout_seconds: float = 5.0
    cspace_read_timeout_seconds: float = 60.0  # between bytes, not for a whole file
    # The longest one fetch of a file may run (MON-35, decided December 12, 2026): twice the front door's 300 seconds,
    # so a large original the visitor gave up on still finishes, but a file that trickles in can't hold a slot forever.
    cspace_fetch_max_seconds: float = Field(default=600.0, gt=0)
    cspace_retries: int = 2  # for transient failures only: no answer, 429, 502, 503, 504
    # Every museum's CollectionSpace is the simulator (the fakecspace package): the local stack, or an AWS environment
    # with simulated_cspace. The admin app's Manual refresh then offers an ETL list made from the simulator's records.
    # Allowed only when every museum's server is a simulator's address (a host name with the label fakecspace, or one
    # under the reserved .test domain the tests use), so never with a real CollectionSpace.
    simulated_cspace: bool = False

    @field_validator("tenants")
    @classmethod
    def _cspace_urls(cls, tenants: dict[str, str]) -> dict[str, str]:
        for tenant, url in tenants.items():
            if not url.startswith(("https://", "http://")):
                raise ValueError(f"the CollectionSpace server for {tenant} must be an http(s) URL")
        return {tenant: url.rstrip("/") for tenant, url in tenants.items()}

    @field_validator("staff_key_secret_ids")
    @classmethod
    def _portals(cls, museums: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        for portal in (portal for portals in museums.values() for portal in portals):
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", portal):
                raise ValueError("a portal's name is lowercase letters, digits and hyphens")
        return museums

    @field_validator("cdn_base_url")
    @classmethod
    def _cdn(cls, url: str) -> str:
        return url.rstrip("/")

    @field_validator("unavailable_base_url")
    @classmethod
    def _base_url(cls, url: str) -> str:
        if url and not url.startswith("https://"):
            raise ValueError("unavailable_base_url must be an https URL")
        return url.rstrip("/")

    @model_validator(mode="after")
    def _tables_only_locally(self) -> Settings:
        if self.create_tables and not self.dynamodb_endpoint:
            raise ValueError("create_tables is for local development: set dynamodb_endpoint (a local stand-in) too")
        if self.log_file and not self.dynamodb_endpoint:
            raise ValueError("log_file is for local development: set dynamodb_endpoint (a local stand-in) too")
        if self.local_cdn and not self.dynamodb_endpoint:
            raise ValueError("local_cdn is for local development: set dynamodb_endpoint (a local stand-in) too")
        if self.cdn_base_url and not self.cdn_base_url.startswith("https://"):
            raise ValueError("cdn_base_url must be an https URL")
        staff = [secret for portals in self.staff_key_secret_ids.values() for secret in portals.values()]
        if len(set(staff)) != len(staff) or set(staff) & set(self.signing_key_secret_ids.values()):
            raise ValueError("each museum's portals need a staff key of their own, never shared with another museum, "
                             "another portal or signed links for restricted files")
        if self.simulated_cspace:
            real = sorted(tenant for tenant, url in self.tenants.items() if not simulator_url(url))
            if real or not self.tenants:
                raise ValueError("simulated_cspace needs every museum's CollectionSpace to be the simulator: "
                                 + ("no museum is set" if not self.tenants else "not " + ", ".join(real)))
        return self


def simulator_url(url: str) -> bool:
    """Whether a CollectionSpace server's URL is the simulator's: a host name with the label fakecspace
    (pahma.fakecspace locally, fakecspace.serena-<env>.internal in AWS) or under .test (the tests)."""
    labels = (urlparse(url).hostname or "").lower().split(".")
    return "fakecspace" in labels or labels[-1] == "test"


@lru_cache
def get_settings() -> Settings:
    return Settings()
