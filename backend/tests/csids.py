"""Synthetic CSIDs for the tests, in CollectionSpace's 23-character form (design: Open questions and findings, CSID
forms; MON-116), each made from a short name, so a test can still say "b1" and "m1"."""
import hashlib

_NAMES: dict[str, str] = {}


def csid(name: str) -> str:
    """The same CSID for the same name, every run."""
    h = hashlib.sha256(name.encode()).hexdigest()
    value = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}"
    _NAMES[value] = name
    return value


def name_of(value: str) -> str:
    """The name a CSID was made from (a CSID not made here is returned as it is)."""
    return _NAMES.get(value, value)
