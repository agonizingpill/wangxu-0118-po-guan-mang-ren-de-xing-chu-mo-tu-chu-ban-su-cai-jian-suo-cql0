-- Copy-budget reservations owned by a material search snapshot.
-- A search holds the printed-copy quota of every distinct permission used by
-- its best printable combination.  A hold is released when the physical plate
-- is recut, the permission is revoked or expires, or the brief is revised, and
-- is converted into a real consumption exactly once when the packet is signed.
CREATE TABLE copy_reservations(
    code TEXT PRIMARY KEY,
    search TEXT NOT NULL UNIQUE REFERENCES material_searches(code),
    request TEXT NOT NULL REFERENCES publisher_requests(code),
    request_revision INTEGER NOT NULL,
    copies INTEGER NOT NULL CHECK(copies>0),
    state TEXT NOT NULL CHECK(state IN ('held','signed','released','unavailable')),
    reason TEXT,
    missing_sections TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL,
    settled_at INTEGER
);
CREATE TABLE copy_reservation_lines(
    reservation TEXT NOT NULL REFERENCES copy_reservations(code),
    plate TEXT NOT NULL,
    revision INTEGER NOT NULL,
    section TEXT NOT NULL,
    category TEXT NOT NULL,
    grant_code TEXT NOT NULL REFERENCES copy_grants(code),
    score REAL NOT NULL,
    PRIMARY KEY(reservation,plate,section)
);
CREATE TABLE copy_reservation_holds(
    reservation TEXT NOT NULL REFERENCES copy_reservations(code),
    grant_code TEXT NOT NULL REFERENCES copy_grants(code),
    copies INTEGER NOT NULL CHECK(copies>0),
    PRIMARY KEY(reservation,grant_code)
);
