CREATE TABLE tactile_plates(code TEXT PRIMARY KEY,title TEXT NOT NULL, collection TEXT NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE engraved_versions(plate TEXT REFERENCES tactile_plates(code),revision INTEGER NOT NULL,
    physical_serial TEXT NOT NULL UNIQUE, recut_ref TEXT NOT NULL UNIQUE,PRIMARY KEY (plate,revision));
CREATE TABLE terrain_sections(plate TEXT NOT NULL,revision INTEGER NOT NULL,code TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('contour','water','wayfinding','legend')),
    title TEXT NOT NULL, tactile_text TEXT NOT NULL, keywords TEXT NOT NULL,
    left_edge INTEGER NOT NULL,bottom_edge INTEGER NOT NULL,right_edge INTEGER NOT NULL,top_edge INTEGER NOT NULL,
    reference_ref TEXT NOT NULL UNIQUE,PRIMARY KEY (plate,revision,code),
    FOREIGN KEY(plate,revision) REFERENCES engraved_versions(plate,revision));
CREATE TABLE copy_grants(code TEXT PRIMARY KEY,plate TEXT NOT NULL,revision INTEGER NOT NULL, audience TEXT NOT NULL,
    permit_ref TEXT NOT NULL UNIQUE, starts_at INTEGER NOT NULL,ends_at INTEGER NOT NULL,
    left_edge INTEGER NOT NULL,bottom_edge INTEGER NOT NULL,right_edge INTEGER NOT NULL,top_edge INTEGER NOT NULL,
    copy_cap INTEGER NOT NULL CHECK(copy_cap>0),active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY(plate,revision) REFERENCES engraved_versions(plate,revision));
CREATE TABLE copy_events(grant_code TEXT REFERENCES copy_grants(code),event_ref TEXT NOT NULL UNIQUE,
    event TEXT NOT NULL CHECK(event IN ('revoked')),seen_at INTEGER NOT NULL);
CREATE TABLE publisher_requests(code TEXT PRIMARY KEY, title TEXT NOT NULL,audience TEXT NOT NULL,
    copies INTEGER NOT NULL CHECK(copies>0), revision INTEGER NOT NULL,required_sections TEXT NOT NULL,
    left_edge INTEGER NOT NULL,bottom_edge INTEGER NOT NULL,right_edge INTEGER NOT NULL,top_edge INTEGER NOT NULL);
CREATE TABLE request_revisions(request TEXT REFERENCES publisher_requests(code),revision INTEGER NOT NULL, proof TEXT NOT NULL,
    PRIMARY KEY(request,revision));
CREATE TABLE material_searches(code TEXT PRIMARY KEY,request TEXT NOT NULL REFERENCES publisher_requests(code),
    request_revision INTEGER NOT NULL, query TEXT NOT NULL, matches TEXT NOT NULL,fingerprint TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE publishing_packets(code TEXT PRIMARY KEY,request TEXT NOT NULL UNIQUE REFERENCES publisher_requests(code),
    search TEXT NOT NULL REFERENCES material_searches(code), evidence TEXT NOT NULL, digest TEXT NOT NULL, signed_at INTEGER NOT NULL);
CREATE TABLE copy_consumptions(packet TEXT REFERENCES publishing_packets(code), grant_code TEXT REFERENCES copy_grants(code),
    printed INTEGER NOT NULL CHECK(printed>0),PRIMARY KEY(packet,grant_code));
