"""Retrieve tactile map sections by lexical affinity, physical coverage and live rights."""
from collections import Counter
import json
from math import log
import re
from unicodedata import normalize

from runtime.errors import BusinessError

from domain import briefs, plates, reservations, rights
from domain.inputs import contains, edges, intersect, now, pack, ref, sha, text

TOKEN = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+", re.I)
HAN = re.compile(r"[\u3400-\u9fff]+")


def tokens(phrase):
    items = TOKEN.findall(normalize("NFKC", phrase).casefold())
    result = []
    for item in items:
        if HAN.fullmatch(item):
            result.extend(item[i:i+2] for i in range(len(item)-1))
        elif len(item) > 1:
            result.append(item)
    return result


def rank_fields(entries, prompt):
    wanted = set(tokens(prompt))
    vectors = []
    for raw in entries:
        source = " ".join((raw["title"], raw["title"], raw["tactile_text"], " ".join(raw["keywords"])))
        vectors.append(Counter(tokens(source)))
    df = Counter(key for variant in vectors for key in wanted & variant.keys())
    values = []
    for entry, wordmap in zip(entries, vectors, strict=True):
        shared = sorted(wanted & wordmap.keys())
        affinity = sum(log(1 + (len(entries)-df[key]+.5)/(df[key]+.5)) * wordmap[key] / (wordmap[key]+.7)
                       for key in shared)
        if affinity > 0:
            values.append((entry, affinity, shared))
    return values


def screen(conn, request, reference):
    if reference["category"] not in request["required_sections"]:
        return None, "section_category"
    climate = edges(request)
    scope = edges(reference)
    overlap = intersect(climate, scope)
    if not overlap:
        return None, "outside_region"
    if not contains(scope, climate):
        return None, "partial_panel"
    supported = rights.candidates(conn, reference, request)
    chosen = next((item for item in supported if item["allowed"]), None)
    if not chosen:
        active_failure = next((row["failure"] for row in supported if row["failure"] in {"copy_area", "copy_quota"}), None)
        reason = active_failure or (supported[0]["failure"] if supported else "no_permission")
        return None, reason
    return chosen, None


def run(conn, body, _role):
    request_key = ref(body, "request")
    latest = briefs.request(conn, request_key)
    label = ref(body, "search")
    query = text(body, "query", 2)
    reservations.settle(conn)
    ranked = rank_fields(plates.active_sections(conn), query)
    candidates, rejected, blocked = [], Counter(), {}
    for entry, matches, keywords in ranked:
        permit, reason = screen(conn, latest, entry)
        if reason:
            rejected[reason] += 1
            blocked.setdefault(entry["category"], Counter())[reason] += 1
            continue
        ratio = intersect(edges(latest),edges(entry)) / (
            (entry["right_edge"]-entry["left_edge"]) * (entry["top_edge"]-entry["bottom_edge"])
        )
        candidates.append({"plate": entry["plate"], "revision": entry["revision"], "section": entry["code"],
                           "category": entry["category"], "title": entry["title"], "matched": keywords,
                           "score": round(matches + ratio * .7, 6), "grant": permit["grant"],
                           "reference": entry["reference_ref"]})
    candidates = sorted(candidates, key=lambda row: (-row["score"], row["plate"], row["section"]))[:18]
    report = {"results": candidates, "excluded": dict(rejected)}
    fingerprint = sha([request_key, latest["revision"], query, report])
    if conn.execute("SELECT 1 FROM material_searches WHERE code=?", (label,)).fetchone():
        raise BusinessError("A search already exists for this reference", code="search_repeat")
    conn.execute("INSERT INTO material_searches VALUES (?,?,?,?,?,?,?)",
                 (label, request_key, latest["revision"], query, pack(report), fingerprint, now(conn)))
    reservation = reservations.create(conn, label, latest, candidates, blocked)
    return {"search": label, "request": request_key, "request_revision": latest["revision"],
            "fingerprint": fingerprint, "reservation": reservation, **report}


def recorded(conn, key, *, verify=True):
    row = conn.execute("SELECT * FROM material_searches WHERE code=?", (key,)).fetchone()
    if row is None:
        raise BusinessError("No tactile search snapshot", 404, code="search_missing")
    found = dict(row)
    try:
        found["matches"] = json.loads(found["matches"])
    except json.JSONDecodeError as error:
        raise BusinessError("The tactile search has no readable evidence", code="search_integrity") from error
    found["intact"] = sha([found["request"], found["request_revision"], found["query"], found["matches"]]) == found["fingerprint"]
    if verify and not found["intact"]:
        raise BusinessError("The tactile search evidence changed after retrieval", code="search_integrity")
    return found


def fresh_selection(conn, snapshot, key):
    request = briefs.current(conn, snapshot["request"], snapshot["request_revision"])
    chosen = next((entry for entry in snapshot["matches"]["results"] if (entry["plate"],entry["section"]) == key), None)
    if chosen is None:
        raise BusinessError("This mapped section was not retrieved for the publishing brief", code="not_ranked")
    source = plates.plate(conn, chosen["plate"])
    if source["revision"] != chosen["revision"]:
        raise BusinessError("The board has been physically re-engraved after search", code="plate_recut")
    slot = plates.get_section(conn, chosen["plate"], chosen["revision"], chosen["section"])
    if not contains(edges(slot),edges(request)):
        raise BusinessError("The stored tactile section cannot cover the required printing crop", code="partial_panel")
    permission = rights.valid_exact(conn, chosen["grant"], slot, request, copies=request["copies"],
                                    reserved=reservations.held_copies(conn, chosen["grant"],
                                                                      exclude=snapshot["code"]))
    return slot, permission, request


def allowed_selection(conn, snapshot, key):
    """Fresh check for a section inside a still-held reservation group."""
    slot, permission, request = fresh_selection(conn, snapshot, key)
    state = reservations.status(conn, snapshot["code"], refresh=False)
    if state["state"] != reservations.HELD:
        reservations.status(conn, snapshot["code"])
        raise BusinessError("The search reservation is no longer held", code="reservation_released")
    reserved = {(item["plate"], item["section"]) for item in state["sections"]}
    if (slot["plate"], slot["code"]) not in reserved:
        raise BusinessError("The reserved tactile combination does not include this section",
                            code="reservation_selection")
    return slot, permission, request, state


def detail(conn, body, _role):
    snapshot = recorded(conn, ref(body, "search"))
    request = briefs.current(conn, snapshot["request"], snapshot["request_revision"])
    output = []
    degraded = Counter()
    for result in snapshot["matches"]["results"]:
        try:
            fresh_selection(conn, snapshot, (result["plate"],result["section"]))
        except BusinessError as failure:
            degraded[failure.code] += 1
        else:
            output.append(result)
    reservation = reservations.status(conn, snapshot["code"])
    return {"search": snapshot["code"], "request": request["code"], "original_count": len(snapshot["matches"]["results"]),
            "available": output, "invalidated": dict(degraded), "reservation": reservation}


def verify_digest(conn, body, _role):
    stored = recorded(conn, ref(body, "search"), verify=False)
    return {"search": stored["code"], "matches_digest": stored["intact"],
            "head_revision": briefs.request(conn, stored["request"])["revision"],
            "reservation": reservations.status(conn, stored["code"])}


def coverage(conn, body, _role):
    snapshot = recorded(conn, ref(body, "search"))
    reviewed = detail(conn, body, "operator")
    actual = briefs.current(conn, snapshot["request"], snapshot["request_revision"])
    by_kind = Counter(item["category"] for item in reviewed["available"])
    unavailable = [tag for tag in actual["required_sections"] if tag not in by_kind]
    return {"search": snapshot["code"], "required": actual["required_sections"],
            "candidate_counts": dict(by_kind), "without_current_candidates": unavailable}
