"""Sign a scoped tactile publication packet after physical edition and budget verification."""
import json

from runtime.errors import BusinessError

from domain import briefs, plates, reservations, rights, search
from domain.inputs import edges, now, pack, ref, sha


def selection(body):
    listed = body.get("selected")
    if not isinstance(listed, list) or not 1 <= len(listed) <= 12:
        raise BusinessError("Choose one to twelve retrieved tactile sections", 422, code="input")
    keys = []
    for item in listed:
        if not isinstance(item, dict):
            raise BusinessError("Publication section needs both board and section", 422, code="input")
        keys.append((ref(item,"plate"),ref(item,"section")))
    if len(set(keys)) != len(keys):
        raise BusinessError("A publication cannot choose the same physical section twice", code="selection_repeat")
    return sorted(keys)


def sign(conn, body, _role):
    code = ref(body, "packet")
    persisted = search.recorded(conn, ref(body, "search"))
    desired = briefs.current(conn, persisted["request"], persisted["request_revision"])
    if conn.execute("SELECT 1 FROM publishing_packets WHERE request=?", (desired["code"],)).fetchone():
        raise BusinessError("A publication packet has already been signed for this brief", code="brief_fixed")
    chosen = selection(body)
    held = reservations.gate(conn, persisted["code"])
    components, grants, kinds = [], set(), set()
    for board, cell in chosen:
        if held is None:
            segment, permission, _ = search.fresh_selection(conn, persisted, (board, cell))
        else:
            segment, permission, _, _ = search.allowed_selection(conn, persisted, (board, cell))
        physical = plates.version(conn, board, segment["revision"])
        components.append({"plate": board, "revision": segment["revision"], "section": cell,
                           "category": segment["category"], "reference": segment["reference_ref"],
                           "physical_serial": physical["physical_serial"], "permission_ref": permission["permit_ref"]})
        kinds.add(segment["category"])
        grants.add(permission["code"])
    lacking = sorted(set(desired["required_sections"]) - kinds)
    if lacking:
        raise BusinessError("Print plan lacks checked tactile sections: " + ", ".join(lacking), code="section_coverage")
    reserved_grants = reservations.confirm(conn, held, desired["copies"], chosen)
    if reserved_grants is not None:
        grants = set(reserved_grants)
    bundle = {"request": desired["code"], "revision": desired["revision"], "copies": desired["copies"],
              "audience": desired["audience"], "bounds": list(edges(desired)), "evidence": components,
              "grant_codes": sorted(grants), "search_digest": persisted["fingerprint"]}
    key = sha(bundle)
    conn.execute("INSERT INTO publishing_packets VALUES (?,?,?,?,?,?)",
                 (code, desired["code"], persisted["code"], pack(bundle), key, now(conn)))
    conn.executemany("INSERT INTO copy_consumptions VALUES (?,?,?)",
                     [(code, grant, desired["copies"]) for grant in sorted(grants)])
    if held is not None:
        reservations.mark_signed(conn, persisted["code"])
    return {"packet": code, "digest": key, **bundle}


def record(conn, key):
    row = conn.execute("SELECT * FROM publishing_packets WHERE code=?", (key,)).fetchone()
    if not row:
        raise BusinessError("No produced tactile publication packet", 404, code="packet_missing")
    converted = dict(row)
    converted["evidence"] = json.loads(converted["evidence"])
    if sha(converted["evidence"]) != converted["digest"]:
        raise BusinessError("Stored tactile evidence fingerprint does not match", code="packet_integrity")
    return converted


def status(conn, body, _role):
    key = ref(body, "packet")
    old = record(conn, key)
    bundle = old["evidence"]
    retired = [region["plate"] for region in bundle["evidence"]
               if plates.plate(conn, region["plate"])["revision"] != region["revision"]]
    expired_grants = []
    moment = now(conn)
    for grant_code in bundle["grant_codes"]:
        grant = rights.permit(conn, grant_code)
        if not grant["active"] or not grant["starts_at"] <= moment < grant["ends_at"]:
            expired_grants.append(grant_code)
    return {"packet": key, "digest": old["digest"], "status": "historical" if retired else "as_printed",
            "recut_count": len(set(retired)), "copies": bundle["copies"], "reuse_requires_permission": bool(expired_grants or retired)}


def show(conn, body, role):
    old = record(conn, ref(body, "packet"))
    bundle = old["evidence"]
    if role == "viewer":
        return {"packet": old["code"], "copies": bundle["copies"], "audience": bundle["audience"],
                "sections": sorted({entry["category"] for entry in bundle["evidence"]}), "digest": old["digest"]}
    return {"packet": old["code"], "signed_at": old["signed_at"], "digest": old["digest"], **bundle}


def budget_trace(conn, body, _role):
    saved = record(conn, ref(body, "packet"))
    line = saved["evidence"]
    moves = conn.execute("SELECT grant_code,printed FROM copy_consumptions WHERE packet=? ORDER BY grant_code",
                         (saved["code"],))
    receipts = [dict(row) for row in moves]
    return {"packet": saved["code"], "printed_copies": line["copies"], "rights_uses": receipts,
            "reconciled": {row["grant_code"] for row in receipts} == set(line["grant_codes"])
            and all(row["printed"] == line["copies"] for row in receipts)}


def preflight(conn, body, _role):
    stored = search.recorded(conn, ref(body, "search"))
    requested = briefs.current(conn, stored["request"], stored["request_revision"])
    checked = []
    cover = set()
    for selected in selection(body):
        try:
            item, authorization, _ = search.fresh_selection(conn, stored, selected)
        except BusinessError as error:
            checked.append({"plate": selected[0], "section": selected[1], "status": error.code})
        else:
            cover.add(item["category"])
            checked.append({"plate": selected[0], "section": selected[1], "status": "allowed", "grant": authorization["code"]})
    missing = sorted(set(requested["required_sections"]) - cover)
    held = reservations.status(conn, stored["code"])
    reserved = {(item["plate"], item["section"]) for item in held["sections"]} if held["state"] == "held" else None
    matches = None if reserved is None else reserved == set(selection(body))
    ready = (not missing and all(item["status"] == "allowed" for item in checked)
             and held["state"] in {"none", "held"} and (matches is None or matches))
    return {"search": stored["code"], "uncovered_sections": missing, "checked": checked,
            "reservation": held, "matches_reserved": matches, "ready": ready}


def evidence_check(conn, body, _role):
    history_item = record(conn, ref(body, "packet"))
    published = history_item["evidence"]
    code = ref(body, "plate")
    section = ref(body, "section")
    reference = ref(body, "reference")
    item = next((value for value in published["evidence"] if (value["plate"], value["section"]) == (code, section)), None)
    if item is None:
        raise BusinessError("There is no citation for that section in the printed packet", 404, code="citation_missing")
    matching = item["reference"] == reference
    current = plates.plate(conn, code)["revision"] == item["revision"]
    return {"packet": history_item["code"], "valid_archive_reference": matching,
            "current_plate": current, "printed_engraving": item["revision"]}


def next_run(conn, body, _role):
    recent = record(conn, ref(body, "packet"))
    facts = recent["evidence"]
    source = briefs.request(conn, facts["request"])
    remaining = []
    for key in facts["grant_codes"]:
        permit = rights.permit(conn, key)
        available = rights.status(conn, permit, source)
        remaining.append(available)
    return {"packet": recent["code"], "request": source["code"], "grant_checks": remaining,
            "would_require_permission_renewal": any(not item["allowed"] for item in remaining)}
