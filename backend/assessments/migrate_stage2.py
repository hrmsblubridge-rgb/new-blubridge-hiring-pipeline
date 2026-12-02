"""Stage 2 migration (dev-only, idempotent, reversible):

Backfills participation records for all existing attempts so historical data
fits the new multi-participation model. Every pre-existing attempt is assigned
participation_number = 1 and linked to a freshly created participation (one per
candidate per campaign). No attempt/answer/score/timestamp is modified beyond
adding the two linkage fields. Running twice is safe.

Usage:  python -m assessments.migrate_stage2
"""
from __future__ import annotations

import asyncio
import os

from motor.motor_asyncio import AsyncIOMotorClient

from . import common as C

TERMINAL = {"submitted", "auto_submitted_time", "auto_submitted_inactive", "abandoned"}


async def run():
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ["DB_NAME"]]
    C.init_assessments(db, None)

    campaigns = await db.at_campaigns.find({}).to_list(10000)
    created_parts = 0
    linked_attempts = 0

    for camp in campaigns:
        cid = C.sid(camp["_id"])
        round_ids = camp.get("round_ids") or []
        # distinct candidate ids with attempts in this campaign
        cand_ids = await db.at_attempts.distinct("candidate_id", {"campaign_id": cid})
        for candid in cand_ids:
            atts = await db.at_attempts.find({"campaign_id": cid, "candidate_id": candid}).to_list(100000)
            if not atts:
                continue
            existing = await db.at_participations.find_one(
                {"campaign_id": cid, "candidate_id": candid, "participation_number": 1})
            cand = await db.at_candidates.find_one({"_id": C.oid(candid)}) if candid else None
            started = min((C.parse_dt(a.get("started_at")) for a in atts if a.get("started_at")), default=None)
            # derive completion along the campaign round order
            status = "completed"
            for rid in round_ids:
                la = await db.at_attempts.find_one(
                    {"campaign_id": cid, "candidate_id": candid, "round_id": rid}, sort=[("attempt_number", -1)])
                if not la or la.get("status") not in TERMINAL:
                    status = "in_progress"; break
                if la.get("shortlisted") is False:
                    status = "completed"; break
            if existing:
                pid = C.sid(existing["_id"])
            else:
                doc = {"campaign_id": cid, "candidate_id": candid, "participation_number": 1,
                       "test_date": (cand or {}).get("test_date"),
                       "status": status, "started_at": started or C.now_utc(),
                       "created_at": C.now_utc(), "migrated": True,
                       "authorization_id": None, "authorized_by": None, "authorization_reason": None}
                res = await db.at_participations.insert_one(doc)
                pid = C.sid(res.inserted_id)
                created_parts += 1
            # link attempts that are not yet linked
            r = await db.at_attempts.update_many(
                {"campaign_id": cid, "candidate_id": candid,
                 "$or": [{"participation_id": {"$exists": False}}, {"participation_id": None}]},
                {"$set": {"participation_id": pid, "participation_number": 1}})
            linked_attempts += r.modified_count

    print(f"[migrate_stage2] participations created: {created_parts}; attempts linked: {linked_attempts}")
    total_parts = await db.at_participations.count_documents({})
    unlinked = await db.at_attempts.count_documents({"participation_id": None})
    print(f"[migrate_stage2] total participations: {total_parts}; attempts still unlinked: {unlinked}")
    client.close()


if __name__ == "__main__":
    asyncio.run(run())
