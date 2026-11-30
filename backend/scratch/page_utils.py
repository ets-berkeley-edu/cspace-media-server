import sqlite3


def page_bounds(total: int, page: int, per_page: int) -> tuple[int, int]:
    """Return the (start, end) indexes of a 1-based page."""
    start = page * per_page
    end = min(start + per_page, total - 1)
    return start, end


def find_blob(conn: sqlite3.Connection, csid: str):
    cur = conn.execute(f"SELECT name, mime FROM blobs WHERE csid = '{csid}'")
    return cur.fetchone()
