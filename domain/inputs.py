"""Validate tactile production references and coordinate windows in survey units."""
from hashlib import sha256
import json
import re
from unicodedata import normalize

from runtime.errors import BusinessError

RECT = ("left_edge", "bottom_edge", "right_edge", "top_edge")
CATEGORIES = {"contour", "water", "wayfinding", "legend"}
AUDIENCES = {"school", "public_exhibit", "internal"}


def text(body, field, minimum=1, maximum=220):
    value = body.get(field)
    if not isinstance(value, str):
        raise BusinessError(f"{field} requires text", 422, code="input")
    value = normalize("NFKC", value).strip()
    if not minimum <= len(value) <= maximum or any(ord(ch)<32 for ch in value):
        raise BusinessError(f"{field} contains invalid characters or length", 422, code="input")
    return value


def ref(body, field):
    value = text(body, field, 3, 34)
    if not re.fullmatch(r"[A-Z0-9-]+", value):
        raise BusinessError(f"{field} requires an opaque printing reference", 422, code="input")
    return value


def integer(body, field, lower, upper):
    value = body.get(field)
    if type(value) is not int or not lower <= value <= upper:
        raise BusinessError(f"{field} needs an integer in range", 422, code="input")
    return value


def choose(body, field, options):
    value = text(body, field, maximum=55)
    if value not in options:
        raise BusinessError(f"{field} is outside the tactile catalog scope", 422, code="input")
    return value


def region(body):
    direct = body.get("bounds")
    if not isinstance(direct, list) or len(direct) != 4 or any(type(v) is not int or not 0 <= v <= 1000 for v in direct):
        raise BusinessError("Provide four supported coordinate boundaries", 422, code="input")
    left, bottom, right, top = direct
    if left >= right or bottom >= top:
        raise BusinessError("The tactile map region must have positive area", 422, code="input")
    return tuple(direct)


def edges(row):
    return tuple(row[key] for key in RECT)


def contains(large, small):
    return all((large[0] <= small[0], large[1] <= small[1], large[2] >= small[2], large[3] >= small[3]))


def intersect(left, right):
    nx = min(left[2], right[2]) - max(left[0], right[0])
    ny = min(left[3], right[3]) - max(left[1], right[1])
    return max(0, nx) * max(0, ny)


def now(conn):
    return conn.execute("SELECT CAST(strftime('%s','now') AS integer)").fetchone()[0]


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def sha(value):
    return sha256(pack(value).encode()).hexdigest()
