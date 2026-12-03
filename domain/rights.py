"""Control requested region, current engraving and printed-copy budgets."""
from runtime.errors import BusinessError

from domain import plates, reservations
from domain.inputs import AUDIENCES, choose, contains, edges, integer, now, ref, region


def permit(conn, key):
    row = conn.execute("SELECT * FROM copy_grants WHERE code=?", (key,)).fetchone()
    if row is None:
        raise BusinessError("Copy permission record not found", 404, code="permit_missing")
    return dict(row)


def register(conn, body, _role):
    key = ref(body, "grant")
    plate = ref(body, "plate")
    revision = integer(body, "revision", 1, 1_000_000)
    if plates.plate(conn, plate)["revision"] != revision:
        raise BusinessError("Copy consent requires the current physical engraving", code="plate_revision")
    audience = choose(body, "audience", AUDIENCES)
    receipt = ref(body, "permit_ref")
    start = integer(body, "starts_at", 1, 4_102_444_800)
    end = integer(body, "ends_at", 1, 4_102_444_800)
    if not 1 <= end - start <= 180 * 86400:
        raise BusinessError("Copy permission duration must be one second to 180 days", 422, code="input")
    bounds = region(body)
    cap = integer(body, "copy_cap", 1, 5000)
    conn.execute(
        "INSERT INTO copy_grants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)",
        (key, plate, revision, audience, receipt, start, end, *bounds, cap),
    )
    return permit(conn, key)


def uses(conn, key):
    return conn.execute(
        "SELECT coalesce(sum(printed),0) FROM copy_consumptions WHERE grant_code=?", (key,),
    ).fetchone()[0]


def status(conn, grant, request, *, moment=None, copies=None, reserved=0):
    time = now(conn) if moment is None else moment
    reason = None
    if not grant["active"] or not grant["starts_at"] <= time < grant["ends_at"]:
        reason = "permission_inactive"
    elif plates.plate(conn, grant["plate"])["revision"] != grant["revision"]:
        reason = "plate_recut"
    elif grant["audience"] != request["audience"]:
        reason = "audience_mismatch"
    elif not contains(edges(grant), edges(request)):
        reason = "copy_area"
    wanted = request["copies"] if copies is None else copies
    free = grant["copy_cap"] - uses(conn, grant["code"]) - reserved
    if reason is None and free < wanted:
        reason = "copy_quota"
    return {"grant": grant["code"], "allowed": reason is None, "failure": reason, "remaining": free}


def candidates(conn, board, request):
    grants = conn.execute(
        "SELECT * FROM copy_grants WHERE plate=? AND revision=? ORDER BY ends_at,code",
        (board["plate"], board["revision"]),
    )
    results = []
    for row in grants:
        permission = dict(row)
        held = reservations.held_copies(conn, permission["code"])
        checked = status(conn, permission, request, reserved=held)
        results.append({**checked, "permit_ref": permission["permit_ref"]})
    return results


def valid_exact(conn, key, board, request, *, copies=None, reserved=0):
    grant = permit(conn, key)
    if (grant["plate"],grant["revision"]) != (board["plate"],board["revision"]):
        raise BusinessError("Copy permission is for a different engraving", code="permission_board")
    report = status(conn, grant, request, copies=copies, reserved=reserved)
    if not report["allowed"]:
        raise BusinessError("Current grant does not cover this physical crop, period or quota", code=report["failure"])
    return grant


def revoke(conn, body, _role):
    key = ref(body, "grant")
    old = permit(conn, key)
    if not old["active"]:
        raise BusinessError("This copy grant is already revoked", code="permission_inactive")
    evidence = ref(body, "event_ref")
    conn.execute("UPDATE copy_grants SET active=0 WHERE code=?", (key,))
    conn.execute("INSERT INTO copy_events VALUES (?,?,'revoked',?)", (key, evidence, now(conn)))
    released = reservations.release_for_grant(conn, key, "permission_inactive")
    return {"grant": key, "revoked": True, "proof": evidence, "released_holds": released}


def audit(conn, body, _role):
    key = ref(body, "grant")
    proof = permit(conn, key)
    consumed = uses(conn, key)
    events = conn.execute("SELECT event_ref,event,seen_at FROM copy_events WHERE grant_code=? ORDER BY seen_at", (key,))
    return {"grant": key, "plate": proof["plate"], "active": bool(proof["active"]),
            "version_current": proof["revision"] == plates.plate(conn, proof["plate"])["revision"],
            "printed": consumed, "remaining": proof["copy_cap"] - consumed,
            "journal": [dict(row) for row in events]}


def summary(conn, body, role):
    key = ref(body, "plate")
    board = plates.plate(conn, key)
    rows = conn.execute("SELECT * FROM copy_grants WHERE plate=? ORDER BY revision,code", (key,))
    totals = {audience: {"permits": 0, "active": 0} for audience in sorted(AUDIENCES)}
    details = []
    moment = now(conn)
    for raw in rows:
        row = dict(raw)
        group = totals[row["audience"]]
        group["permits"] += 1
        live = row["active"] and row["revision"] == board["revision"] and row["starts_at"] <= moment < row["ends_at"]
        group["active"] += int(bool(live))
        if role != "viewer":
            details.append({"grant": row["code"], "active_now": bool(live), "revision": row["revision"]})
    return {"plate": key, "audiences": totals, "details": details}


def preview(conn, body, _role):
    key = ref(body, "grant")
    permission = permit(conn, key)
    outline = region(body)
    proposed = dict(zip(("left_edge", "bottom_edge", "right_edge", "top_edge"), outline, strict=True))
    proposed["audience"] = choose(body, "audience", AUDIENCES)
    proposed["copies"] = integer(body, "copies", 1, 5000)
    found = status(conn, permission, proposed, reserved=reservations.held_copies(conn, key))
    return {**found, "plate": permission["plate"], "edition": permission["revision"],
            "requested_bounds": list(outline), "permission_bounds": list(edges(permission))}


def consumption(conn, body, _role):
    key = ref(body, "grant")
    grant = permit(conn, key)
    rows = conn.execute(
        "SELECT p.code,p.request,p.signed_at,c.printed FROM publishing_packets p "
        "JOIN copy_consumptions c ON c.packet=p.code WHERE c.grant_code=? ORDER BY p.signed_at,p.code",
        (key,),
    )
    return {"grant": key, "permission": grant["permit_ref"], "print_runs": [dict(row) for row in rows],
            "copy_budget": grant["copy_cap"], "remaining": grant["copy_cap"] - uses(conn, key)}


def available_on(conn, body, _role):
    board = plates.plate(conn, ref(body, "plate"))
    audience = choose(body, "audience", AUDIENCES)
    moment = now(conn)
    rows = conn.execute("SELECT * FROM copy_grants WHERE plate=? AND revision=? AND audience=? ORDER BY code",
                        (board["code"], board["revision"], audience))
    usable = []
    for grant in rows:
        if grant["active"] and grant["starts_at"] <= moment < grant["ends_at"]:
            held = reservations.held_copies(conn, grant["code"])
            usable.append({"grant": grant["code"], "expires_at": grant["ends_at"],
                           "held_copies": held,
                           "available_copies": grant["copy_cap"] - uses(conn, grant["code"]) - held})
    return {"plate": board["code"], "revision": board["revision"], "audience": audience, "current": usable}
