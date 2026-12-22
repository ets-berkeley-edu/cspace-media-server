"""What Serena accepts as a CollectionSpace CSID (design: Open questions and findings, CSID forms; MON-116).

CollectionSpace makes a CSID in one of two forms, always lowercase hexadecimal:

- 23 characters, 8-4-4-4 (``59a733dd-d641-4e1a-8552``): every record and Blob created through the services API, which
  keeps the first four groups of a UUID;
- 36 characters, a whole UUID, 8-4-4-4-12: a record loaded through the Import service without a CSID of its own.

Uppercase isn't accepted: a name with uppercase would be a different document. The version 4 digits aren't required,
since an import may give its own CSID. The check keeps malformed paths out and lets the recall form tell an
identification number from a CSID; whether a Blob is served is decided by the daily servable list."""
import re

CSID_PATTERN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}(?:-[0-9a-f]{12})?")


def is_csid(value: str) -> bool:
    return CSID_PATTERN.fullmatch(value) is not None
