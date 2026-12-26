"""The viewing record: which signed-in staff member was sent which internal image (design: The viewing record, D343 and
D345; MON-129).

One record for each internal image, saved before the image's address is given, so that none is sent without one. The
person is the code their portal put in the staff link, never a name. The app only adds records: in AWS it can't read,
change or delete them (deploy/terraform/modules/core/viewing.tf), and DynamoDB deletes each one after
viewing_record_days. deploy/viewing_record.py reads them. The code is never logged."""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta

from botocore.exceptions import BotoCoreError, ClientError

from . import tables
from .store import Store

log = logging.getLogger("serena.viewing")


def save(store: Store, tenant: str, portal: str, person: str, blob_csid: str, media_csid: str | None, size: str,
         now: datetime, days: int) -> bool:
    """Whether the record was saved. If not, the caller must not send the image. `size`: a derivative or "original"."""
    at = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
    item = {
        "pk": {"S": f"{tenant}#{blob_csid}"}, "sk": {"S": f"{at}#{secrets.token_hex(8)}"},
        "person": {"S": f"{tenant}#{person}"}, "at": {"S": at}, "portal": {"S": portal}, "size": {"S": size},
        "expires_at": {"N": str(int((now + timedelta(days=days)).timestamp()))},
    }
    if media_csid:
        item["media_csid"] = {"S": media_csid}
    try:
        store.client.put_item(TableName=store.table(tables.VIEWING_RECORD), Item=item,
                              ConditionExpression="attribute_not_exists(pk)")  # never over another record
    except (ClientError, BotoCoreError) as error:
        # Only what kind of error: its text could carry the record, and so the person's code.
        code = error.response.get("Error", {}).get("Code") if isinstance(error, ClientError) else None
        log.error("viewing record not saved: the image isn't sent",
                  extra={"museum": tenant, "error": code or type(error).__name__})
        return False
    return True
