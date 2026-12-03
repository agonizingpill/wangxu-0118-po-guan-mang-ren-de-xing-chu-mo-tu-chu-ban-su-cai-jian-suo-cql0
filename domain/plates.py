"""Distinguish engraved map boards, physical recuts and the regions each tactile section covers."""
import json

from runtime.errors import BusinessError

from domain import reservations
from domain.inputs import CATEGORIES, choose, edges, integer, pack, ref, region, text


def plate(conn, key):
    row = conn.execute("SELECT * FROM tactile_plates WHERE code=?", (key,)).fetchone()
    if row is None:
        raise BusinessError("No tactile map board for this reference", 404, code="plate_missing")
    return dict(row)


def version(conn, key, number):
    row = conn.execute("SELECT * FROM engraved_versions WHERE plate=? AND revision=?", (key, number)).fetchone()
    if row is None:
        raise BusinessError("Physical engraving revision not found", 404, code="plate_version_missing")
    return dict(row)


def get_section(conn, key, number, cell):
    found = conn.execute(
        "SELECT * FROM terrain_sections WHERE plate=? AND revision=? AND code=?", (key, number, cell),
    ).fetchone()
    if found is None:
        raise BusinessError("No terrain section for this board edition", 404, code="section_missing")
    output = dict(found)
    output["keywords"] = json.loads(output["keywords"])
    return output


def register(conn, body, _role):
    code = ref(body, "plate")
    title = text(body, "title", 3, 100)
    collection = ref(body, "collection")
    physical = ref(body, "physical_serial")
    docket = ref(body, "recut_ref")
    conn.execute("INSERT INTO tactile_plates VALUES (?,?,?,1)", (code, title, collection))
    conn.execute("INSERT INTO engraved_versions VALUES (?,1,?,?)", (code, physical, docket))
    return {**plate(conn, code), "proof": version(conn, code, 1)}


def recut(conn, body, _role):
    code = ref(body, "plate")
    model = plate(conn, code)
    expected = integer(body, "expected_revision", 1, 1_000_000)
    if model["revision"] != expected:
        raise BusinessError("The engraved plate has a newer physical revision", code="plate_revision")
    physical = ref(body, "physical_serial")
    docket = ref(body, "recut_ref")
    updated = expected + 1
    conn.execute("INSERT INTO engraved_versions VALUES (?,?,?,?)", (code, updated, physical, docket))
    conn.execute("UPDATE tactile_plates SET revision=? WHERE code=?", (updated, code))
    unbound = conn.execute(
        "SELECT count(*) FROM copy_grants WHERE plate=? AND revision<? AND active=1", (code, updated),
    ).fetchone()[0]
    released = reservations.release_for_plate(conn, code, "plate_recut")
    return {"plate": code, "revision": updated, "serial": physical, "outdated_grants": unbound,
            "released_holds": released}


def tags(body):
    values = body.get("keywords")
    if not isinstance(values, list) or not 1 <= len(values) <= 10:
        raise BusinessError("One to ten tactile part keywords are required", 422, code="input")
    trimmed = [text({"tag": item}, "tag", 1, 45).casefold() for item in values]
    if len(set(trimmed)) != len(trimmed):
        raise BusinessError("Duplicate tactile keyword on this section", 422, code="keyword_duplicate")
    return trimmed


def add_section(conn, body, _role):
    key = ref(body, "plate")
    outline = plate(conn, key)
    actual = integer(body, "revision", 1, 1_000_000)
    if outline["revision"] != actual:
        raise BusinessError("Cannot annotate an obsolete engraving with a current section", code="plate_revision")
    cell = ref(body, "section")
    category = choose(body, "category", CATEGORIES)
    title = text(body, "title", 3, 90)
    label = text(body, "tactile_text", 8, 250)
    kind = pack(tags(body))
    coordinate = region(body)
    source = ref(body, "reference_ref")
    conn.execute("INSERT INTO terrain_sections VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (key, actual, cell, category, title, label, kind, *coordinate, source))
    material = get_section(conn, key, actual, cell)
    return {"plate": key, "section": cell, "category": category, "bounds": list(edges(material))}


def index(conn, body, role):
    key = ref(body, "plate")
    item = plate(conn, key)
    cuts = conn.execute("SELECT revision,physical_serial,recut_ref FROM engraved_versions WHERE plate=? ORDER BY revision", (key,))
    count = conn.execute("SELECT count(*) FROM terrain_sections WHERE plate=? AND revision=?", (key, item["revision"])).fetchone()[0]
    found = {"plate": key, "current_revision": item["revision"], "title": item["title"], "current_sections": count}
    if role != "viewer":
        found["engraving_history"] = [dict(row) for row in cuts]
    return found


def active_sections(conn):
    query = ("SELECT s.* FROM terrain_sections s JOIN tactile_plates p ON p.code=s.plate "
             "WHERE p.revision=s.revision ORDER BY s.plate,s.code")
    records = []
    for row in conn.execute(query):
        segment = dict(row)
        segment["keywords"] = json.loads(segment["keywords"])
        records.append(segment)
    return records


def synopsis(conn, body, _role):
    current = plate(conn, ref(body, "plate"))
    entries = conn.execute(
        "SELECT code,category,left_edge,bottom_edge,right_edge,top_edge FROM terrain_sections "
        "WHERE plate=? AND revision=? ORDER BY category,code",
        (current["code"], current["revision"]),
    )
    return {"plate": current["code"], "revision": current["revision"],
            "sections": [{"section": row["code"], "category": row["category"], "bounds": list(edges(row))} for row in entries]}


def compare_versions(conn, body, _role):
    board = ref(body, "plate")
    previous = integer(body, "from_revision", 1, 1_000_000)
    latest = plate(conn, board)["revision"]
    old = version(conn, board, previous)
    new = version(conn, board, latest)
    labels = {}
    for revision in {previous, latest}:
        rows = conn.execute("SELECT code,reference_ref FROM terrain_sections WHERE plate=? AND revision=?", (board, revision))
        labels[revision] = {row["code"]: row["reference_ref"] for row in rows}
    previous_set = set(labels[previous])
    current_set = set(labels[latest])
    changed = sorted(cell for cell in previous_set & current_set if labels[previous][cell] != labels[latest][cell])
    return {"plate": board, "before_serial": old["physical_serial"], "current_serial": new["physical_serial"],
            "retired_sections": sorted(previous_set-current_set), "added_sections": sorted(current_set-previous_set),
            "new_material_for_section": changed}


def by_collection(conn, body, _role):
    key = ref(body, "collection")
    query = (
        "SELECT p.code,p.title,p.revision,count(s.code) AS sections FROM tactile_plates p "
        "LEFT JOIN terrain_sections s ON (s.plate,s.revision)=(p.code,p.revision) "
        "WHERE p.collection=? GROUP BY p.code,p.title,p.revision ORDER BY p.code"
    )
    return {"collection": key, "current_plates": [dict(row) for row in conn.execute(query, (key,))]}
