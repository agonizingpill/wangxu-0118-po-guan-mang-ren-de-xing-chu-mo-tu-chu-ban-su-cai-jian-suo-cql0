"""Capture physical area, audience and required tactile sections for a publishing request."""
import json

from runtime.errors import BusinessError

from domain import reservations
from domain.inputs import AUDIENCES, CATEGORIES, RECT, choose, edges, integer, pack, ref, region, text


def request(conn, key):
    found = conn.execute("SELECT * FROM publisher_requests WHERE code=?", (key,)).fetchone()
    if found is None:
        raise BusinessError("Tactile publication request not found", 404, code="request_missing")
    info = dict(found)
    info["required_sections"] = json.loads(info["required_sections"])
    return info


def wanted(body):
    raw = body.get("required_sections")
    if not isinstance(raw, list) or not 1 <= len(raw) <= len(CATEGORIES):
        raise BusinessError("Choose one or more required terrain section kinds", 422, code="input")
    values = [choose({"kind": item}, "kind", CATEGORIES) for item in raw]
    if len(set(values)) != len(values):
        raise BusinessError("Section kinds must be distinct on the publishing brief", code="section_repeat")
    return sorted(values)


def shape(body):
    title = text(body, "title", 4, 120)
    audience = choose(body, "audience", AUDIENCES)
    batch = integer(body, "copies", 1, 5000)
    required = wanted(body)
    coordinates = region(body)
    return title, audience, batch, required, coordinates


def revision_evidence(conn, code, revision, title, audience, copies, required, bounds, proof):
    snapshot = pack({"title": title, "audience": audience, "copies": copies, "required_sections": required,
                     "bounds": list(bounds), "proof_ref": proof})
    conn.execute("INSERT INTO request_revisions VALUES (?,?,?)", (code, revision, snapshot))


def create(conn, body, _role):
    key = ref(body, "request")
    title, audience, copies, required, bounds = shape(body)
    proof = ref(body, "proof_ref")
    conn.execute("INSERT INTO publisher_requests VALUES (?,?,?,?,1,?,?,?,?,?)",
                 (key, title, audience, copies, pack(required), *bounds))
    revision_evidence(conn, key, 1, title, audience, copies, required, bounds, proof)
    return request(conn, key)


def improve(conn, body, _role):
    key = ref(body, "request")
    frozen = request(conn, key)
    prior = integer(body, "expected_revision", 1, 1_000_000)
    if frozen["revision"] != prior:
        raise BusinessError("The region brief has already been revised", code="brief_stale")
    if conn.execute("SELECT 1 FROM publishing_packets WHERE request=?", (key,)).fetchone():
        raise BusinessError("An existing publication packet fixes this physical brief", code="brief_fixed")
    title, audience, copies, required, bounds = shape(body)
    if (title, audience, copies, required, bounds) == (
        frozen["title"], frozen["audience"], frozen["copies"], frozen["required_sections"], edges(frozen)
    ):
        raise BusinessError("The intended tactile publication is unchanged", code="brief_same")
    proof = ref(body, "proof_ref")
    conn.execute(
        "UPDATE publisher_requests SET title=?,audience=?,copies=?,revision=?,required_sections=?,"
        "left_edge=?,bottom_edge=?,right_edge=?,top_edge=? WHERE code=?",
        (title, audience, copies, prior + 1, pack(required), *bounds, key),
    )
    revision_evidence(conn, key, prior + 1, title, audience, copies, required, bounds, proof)
    released = reservations.release_for_request(conn, key, "brief_revised")
    return {**request(conn, key), "released_holds": released}


def current(conn, key, expected):
    newest = request(conn, key)
    if newest["revision"] != expected:
        raise BusinessError("Search must be rerun for the revised print area", code="brief_stale")
    return newest


def detail(conn, body, _role):
    current = request(conn, ref(body, "request"))
    ticket = conn.execute("SELECT code FROM publishing_packets WHERE request=?", (current["code"],)).fetchone()
    return {**current, "state": "published" if ticket else "open", "packet": ticket["code"] if ticket else None}


def history(conn, body, _role):
    existing = request(conn, ref(body, "request"))
    query = "SELECT revision,proof FROM request_revisions WHERE request=? ORDER BY revision"
    items = [{**json.loads(row["proof"]), "revision": row["revision"], "current": row["revision"]==existing["revision"]}
             for row in conn.execute(query, (existing["code"],))]
    return {"request": existing["code"], "revisions": items}


def label_diff(conn, body, _role):
    report = request(conn, ref(body, "request"))
    row = conn.execute(
        "SELECT proof FROM request_revisions WHERE request=? AND revision=?",
        (report["code"], integer(body, "revision", 1, 1_000_000)),
    ).fetchone()
    if row is None:
        raise BusinessError("No prior region brief at that revision", 404, code="brief_missing")
    baseline = json.loads(row["proof"])
    actual = {"bounds": list(edges(report)), **{key: report[key] for key in ("copies", "audience", "required_sections")}}
    changes = {key: {"previous": baseline[key], "current": value} for key, value in actual.items()
               if baseline[key] != value}
    return {"request": report["code"], "current_revision": report["revision"], "differences": changes}


def revision_grade(conn, body, _role):
    report = request(conn, ref(body, "request"))
    requested = integer(body, "copies", 1, 5000)
    selected = region(body)
    changed = {field: value for field, value in zip(RECT, selected) if report[field] != value}
    return {"request": report["code"], "changes": changed, "copy_delta": requested - report["copies"],
            "needs_new_request_revision": bool(changed) or requested != report["copies"]}


def section_map(conn, body, _role):
    from domain.inputs import contains

    report = request(conn, ref(body, "request"))
    query = (
        "SELECT s.category,s.left_edge,s.bottom_edge,s.right_edge,s.top_edge FROM terrain_sections s "
        "JOIN tactile_plates p ON (p.code,p.revision)=(s.plate,s.revision) ORDER BY s.category"
    )
    counts = {tag: 0 for tag in report["required_sections"]}
    for row in conn.execute(query):
        name = row["category"]
        if name in counts and contains(edges(row), edges(report)):
            counts[name] += 1
    return {"request": report["code"], "revision": report["revision"], "available_geometry": counts,
            "structural_gaps": [key for key, size in counts.items() if not size]}


def list_open(conn, body, _role):
    audience = choose(body, "audience", AUDIENCES)
    limit = integer(body, "limit", 1, 100)
    query = (
        "SELECT r.code,r.title,r.revision,r.copies,r.required_sections FROM publisher_requests r "
        "LEFT JOIN publishing_packets p ON p.request=r.code WHERE r.audience=? AND p.code IS NULL "
        "ORDER BY r.code LIMIT ?"
    )
    reports = []
    for row in conn.execute(query, (audience, limit)):
        item = dict(row)
        item["required_sections"] = json.loads(item["required_sections"])
        reports.append(item)
    return {"audience": audience, "open_requests": reports}
