"""Seed measured schematic terrain sections and a synthetic school printing window."""
from domain import publication, search
from domain.inputs import now, pack


def seed(conn):
    conn.executemany("INSERT OR IGNORE INTO tactile_plates VALUES (?,?,?,1)",
                     [("PLATE-RIDGE","南丘地形凸点板","COLLECT-HILLS"),
                      ("PLATE-POND","南丘池塘低区凸线板","COLLECT-HILLS")])
    conn.executemany("INSERT OR IGNORE INTO engraved_versions VALUES (?,1,?,?)",
                     [("PLATE-RIDGE","WOOD-RIDGE-1","RECUT-RIDGE-1"), ("PLATE-POND","WOOD-POND-1","RECUT-POND-1")])
    parts = [
        ("PLATE-RIDGE","SEC-LINES","contour","缓坡等高线","由路肩向台地连读三层凸线。",["缓坡","地形","台地"],(0,0,60,60),"REG-RIDGE-1"),
        ("PLATE-RIDGE","SEC-KEY","legend","缓坡触图图例","解释坡度、缓坡和触图方向标。",["缓坡","图例","标志"],(0,0,65,65),"REG-KEY-1"),
        ("PLATE-POND","SEC-POND","water","浅池水纹","水面以连续波纹摸读。",["浅池","波纹","缓坡"],(20,20,80,80),"REG-POND-1"),
    ]
    conn.executemany("INSERT OR IGNORE INTO terrain_sections VALUES (?,1,?,?,?,?,?,?,?,?,?,?)",
                     [(plate,code,kind,title,words,pack(tags),*coords,ref) for plate,code,kind,title,words,tags,coords,ref in parts])
    time = now(conn)
    conn.execute(
        "INSERT OR IGNORE INTO copy_grants VALUES ('GRANT-RIDGE','PLATE-RIDGE',1,'school','RIGHT-RIDGE-1',?,?,0,0,65,65,40,1)",
        (time-60,time+7200),
    )
    conn.execute("INSERT OR IGNORE INTO publisher_requests VALUES ('REQ-SCHOOL','南丘坡面学校触读',"
                 "'school',12,1,?,0,0,40,40)", (pack(["contour","legend"]),))
    proof = {"title":"南丘坡面学校触读","audience":"school","copies":12,"required_sections":["contour","legend"],
             "bounds":[0,0,40,40],"proof_ref":"REQUEST-DEMO"}
    conn.execute("INSERT OR IGNORE INTO request_revisions VALUES ('REQ-SCHOOL',1,?)", (pack(proof),))


def demo(conn):
    picks = search.run(conn, {"request":"REQ-SCHOOL","search":"SEARCH-DEMO","query":"缓坡"}, "operator")
    filled = [{"plate": item["plate"],"section": item["section"]} for item in picks["results"]]
    issued = publication.sign(conn, {"search": "SEARCH-DEMO", "packet":"PACKET-DEMO","selected": filled}, "admin")
    return {"search": picks, "publication": issued}
