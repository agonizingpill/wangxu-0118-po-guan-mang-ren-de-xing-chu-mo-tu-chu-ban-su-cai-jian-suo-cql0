"""Hold printed-copy quota for the best printable combination found by a search.

A search snapshot owns at most one reservation.  The reservation picks one
ranked section for every required terrain kind, keeping the highest total score
whose permissions can still cover the brief.  When no complete combination is
printable the reservation records why it holds nothing, so the printed budget
is left untouched.  Invalidating events (physical recut, revoked permission,
expired window, revised brief) release the whole group at once.
"""
from collections import Counter
import json

from runtime.errors import BusinessError

from domain import rights
from domain.inputs import now, pack

HELD = "held"
SIGNED = "signed"
RELEASED = "released"
UNAVAILABLE = "unavailable"


def _moment(conn, moment):
    return now(conn) if moment is None else moment


def held_copies(conn, grant_code, *, exclude=None):
    query = (
        "SELECT coalesce(sum(h.copies),0) FROM copy_reservation_holds h "
        "JOIN copy_reservations r ON r.code=h.reservation "
        "WHERE h.grant_code=? AND r.state='held'"
    )
    arguments = [grant_code]
    if exclude is not None:
        query += " AND r.code<>?"
        arguments.append(exclude)
    return conn.execute(query, arguments).fetchone()[0]


def free_copies(conn, grant_code, *, exclude=None):
    grant = rights.permit(conn, grant_code)
    return grant["copy_cap"] - rights.uses(conn, grant_code) - held_copies(conn, grant_code, exclude=exclude)


def releases(conn, reservation, reason, moment):
    """Move one held group to released and return the settled volume."""
    volume = conn.execute(
        "SELECT coalesce(sum(copies),0) FROM copy_reservation_holds WHERE reservation=?", (reservation,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE copy_reservations SET state=?,reason=?,settled_at=? WHERE code=? AND state='held'",
        (RELEASED, reason, moment, reservation),
    )
    return volume


def release(conn, reservation, reason):
    """Release a held group by its own code, leaving signed groups untouched."""
    return releases(conn, reservation, reason, now(conn))


def release_for_grant(conn, grant_code, reason="permission_inactive"):
    moment = now(conn)
    released = 0
    query = (
        "SELECT DISTINCT h.reservation FROM copy_reservation_holds h "
        "JOIN copy_reservations r ON r.code=h.reservation "
        "WHERE h.grant_code=? AND r.state='held'"
    )
    for row in conn.execute(query, (grant_code,)).fetchall():
        released += releases(conn, row[0], reason, moment)
    return released


def release_for_plate(conn, plate_code, reason="plate_recut"):
    moment = now(conn)
    released = 0
    query = (
        "SELECT DISTINCT l.reservation FROM copy_reservation_lines l "
        "JOIN copy_reservations r ON r.code=l.reservation "
        "WHERE l.plate=? AND r.state='held'"
    )
    for row in conn.execute(query, (plate_code,)).fetchall():
        released += releases(conn, row[0], reason, moment)
    return released


def release_for_request(conn, request_code, reason="brief_revised"):
    moment = now(conn)
    released = 0
    query = "SELECT code FROM copy_reservations WHERE request=? AND state='held'"
    for row in conn.execute(query, (request_code,)).fetchall():
        released += releases(conn, row[0], reason, moment)
    return released


def settle(conn, moment=None):
    """Release every held group whose physical edition, permission or brief moved."""
    moment = _moment(conn, moment)
    released = 0
    rows = conn.execute("SELECT * FROM copy_reservations WHERE state='held'").fetchall()
    for row in rows:
        reason = invalidation(conn, row, moment)
        if reason:
            released += releases(conn, row["code"], reason, moment)
    return released


def invalidation(conn, reservation, moment):
    brief = conn.execute("SELECT revision FROM publisher_requests WHERE code=?", (reservation["request"],)).fetchone()
    if brief is None or brief["revision"] != reservation["request_revision"]:
        return "brief_revised"
    gone = conn.execute(
        "SELECT 1 FROM copy_reservation_lines l LEFT JOIN copy_grants g ON g.code=l.grant_code "
        "LEFT JOIN tactile_plates p ON p.code=l.plate WHERE l.reservation=? AND "
        "(g.code IS NULL OR p.code IS NULL OR p.revision<>l.revision "
        "OR g.revision<>l.revision OR g.active=0 OR g.starts_at>? OR g.ends_at<=?) LIMIT 1",
        (reservation["code"], moment, moment),
    ).fetchone()
    if gone:
        recut = conn.execute(
            "SELECT 1 FROM copy_reservation_lines l JOIN tactile_plates p ON p.code=l.plate "
            "WHERE l.reservation=? AND p.revision<>l.revision LIMIT 1", (reservation["code"],),
        ).fetchone()
        return "plate_recut" if recut else "permission_inactive"
    return None


def printable(conn, search_code, candidates, required, copies, excluded):
    """Choose the highest-scoring section per kind whose permissions can still hold the run."""
    chosen, missing, reasons = [], [], {}
    for kind in required:
        usable = [item for item in candidates
                  if item["category"] == kind and free_copies(conn, item["grant"], exclude=search_code) >= copies]
        if usable:
            chosen.append(usable[0])
            continue
        missing.append(kind)
        rejected = excluded.get(kind, Counter())
        if any(item["category"] == kind for item in candidates) or rejected.get("copy_quota"):
            reasons[kind] = "copy_quota"
        else:
            reasons[kind] = "section_coverage"
    if missing:
        reason = "copy_quota" if any(value == "copy_quota" for value in reasons.values()) else "section_coverage"
        return chosen, missing, reason
    return chosen, [], None


def create(conn, search_code, brief, candidates, excluded=None):
    copies = brief["copies"]
    chosen, missing, reason = printable(conn, search_code, candidates, brief["required_sections"],
                                        copies, excluded or {})
    state = HELD if not missing else UNAVAILABLE
    moment = now(conn)
    conn.execute(
        "INSERT INTO copy_reservations VALUES (?,?,?,?,?,?,?,?,?,NULL)",
        (search_code, search_code, brief["code"], brief["revision"], copies, state, reason,
         pack(missing), moment),
    )
    for item in chosen:
        conn.execute(
            "INSERT INTO copy_reservation_lines VALUES (?,?,?,?,?,?,?)",
            (search_code, item["plate"], item["revision"], item["section"], item["category"],
             item["grant"], item["score"]),
        )
    if state != HELD:
        return status(conn, search_code, refresh=False)
    grants = sorted({item["grant"] for item in chosen})
    conn.executemany("INSERT INTO copy_reservation_holds VALUES (?,?,?)",
                     [(search_code, grant, copies) for grant in grants])
    return status(conn, search_code, refresh=False)


def status(conn, search_code, *, refresh=True):
    if refresh:
        settle(conn)
    row = conn.execute("SELECT * FROM copy_reservations WHERE search=?", (search_code,)).fetchone()
    if row is None:
        return {"state": "none", "reason": None, "copies": 0, "grants": [], "sections": [],
                "missing_sections": []}
    lines = conn.execute(
        "SELECT plate,revision,section,category,grant_code,score FROM copy_reservation_lines "
        "WHERE reservation=? ORDER BY category,score DESC,plate,section", (search_code,),
    ).fetchall()
    return {
        "state": row["state"],
        "reason": row["reason"],
        "copies": row["copies"],
        "grants": sorted({line["grant_code"] for line in lines}) if row["state"] != UNAVAILABLE else [],
        "sections": [{"plate": line["plate"], "revision": line["revision"], "section": line["section"],
                      "category": line["category"], "score": line["score"]} for line in lines],
        "missing_sections": json.loads(row["missing_sections"]),
        "reserved_at": row["created_at"],
        "settled_at": row["settled_at"],
    }


def gate(conn, search_code):
    """Reject a packet whose held group is gone; return the live report (or None)."""
    report = status(conn, search_code)
    if report["state"] == "none":
        return None
    if report["state"] == SIGNED:
        raise BusinessError("This search reservation was already printed", code="reservation_consumed")
    if report["state"] == RELEASED:
        reason = report["reason"] or "permission_inactive"
        raise BusinessError("The reserved permission group no longer applies: " + reason,
                            code="brief_stale" if reason == "brief_revised" else reason)
    if report["state"] == UNAVAILABLE:
        reason = report["reason"] or "section_coverage"
        missing = ", ".join(report["missing_sections"])
        raise BusinessError("No complete printed combination could be reserved" + (": " + missing if missing else ""),
                            code=reason)
    return report


def confirm(conn, report, copies, selected):
    """Check the packet against the held combination and return its grants."""
    if report is None:
        return None
    reserved = {(item["plate"], item["section"]) for item in report["sections"]}
    if reserved != set(selected):
        raise BusinessError("The packet must print exactly the reserved tactile sections", code="reservation_selection")
    if report["copies"] != copies:
        raise BusinessError("Reserved copy volume no longer matches the brief", code="reservation_volume")
    grants = report["grants"]
    for grant_code in grants:
        grant = rights.permit(conn, grant_code)
        if rights.uses(conn, grant_code) + copies > grant["copy_cap"]:
            raise BusinessError("Current grant quota cannot cover the reserved run", code="copy_quota")
    return grants


def mark_signed(conn, search_code):
    moment = now(conn)
    conn.execute("UPDATE copy_reservations SET state=?,settled_at=? WHERE code=? AND state=?",
                 (SIGNED, moment, search_code, HELD))
