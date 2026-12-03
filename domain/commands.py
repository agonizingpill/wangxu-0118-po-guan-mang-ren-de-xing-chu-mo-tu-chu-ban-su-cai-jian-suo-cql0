"""Expose the tactile board inventory, rights evaluation and scoped publishing records."""
from domain import briefs, plates, publication, rights, search

READ = {"admin", "operator", "viewer"}
WORK = {"admin", "operator"}
ADMIN = {"admin"}

OPERATIONS = {
    "plate.register": (plates.register, ADMIN),
    "plate.recut": (plates.recut, ADMIN),
    "plate.section": (plates.add_section, WORK),
    "plate.view": (plates.index, READ),
    "plate.synopsis": (plates.synopsis, READ),
    "plate.compare": (plates.compare_versions, WORK),
    "plate.collection": (plates.by_collection, READ),
    "permit.issue": (rights.register, ADMIN),
    "permit.revoke": (rights.revoke, ADMIN),
    "permit.audit": (rights.audit, WORK),
    "permit.summary": (rights.summary, READ),
    "permit.check": (rights.preview, WORK),
    "permit.prints": (rights.consumption, WORK),
    "permit.available": (rights.available_on, WORK),
    "brief.open": (briefs.create, WORK),
    "brief.revise": (briefs.improve, WORK),
    "brief.view": (briefs.detail, READ),
    "brief.history": (briefs.history, WORK),
    "brief.diff": (briefs.label_diff, WORK),
    "brief.estimate_revision": (briefs.revision_grade, WORK),
    "brief.section_map": (briefs.section_map, READ),
    "brief.outstanding": (briefs.list_open, READ),
    "search.rank": (search.run, WORK),
    "search.view": (search.detail, READ),
    "search.digest": (search.verify_digest, WORK),
    "search.coverage": (search.coverage, READ),
    "packet.preflight": (publication.preflight, WORK),
    "packet.sign": (publication.sign, ADMIN),
    "packet.view": (publication.show, READ),
    "packet.status": (publication.status, READ),
    "packet.copies": (publication.budget_trace, WORK),
    "packet.evidence": (publication.evidence_check, WORK),
    "packet.reprint_rights": (publication.next_run, WORK),
}

NO_REPLAY = {
    "search.view", "search.digest", "search.coverage",
    "packet.view", "packet.status", "packet.copies", "packet.evidence", "packet.reprint_rights",
    "permit.audit", "permit.summary", "permit.check", "permit.prints", "permit.available",
}
