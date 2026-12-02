"""Stage-1 migration: convert per-campaign rounds into reusable round templates,
move the per-campaign question bank onto rounds (round_id), and set campaign.round_ids.
Idempotent. Non-destructive (history/attempts untouched). Dev DB only.
"""
import os
from pymongo import MongoClient

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
assert os.environ["DB_NAME"] == "hiring_ai_testing", "Refusing to run outside dev DB"

DEFAULTS = {
    "thank_you_message": "Thank you for completing the assessment.",
    "continue_label": "Continue to Next Round",
    "final_label": "Finish",
    "form_fields": [],
    "active": True,
    "is_template": True,
}

report = {"campaigns": 0, "rounds_templated": 0, "questions_assigned": 0, "skipped_campaigns": 0}

for camp in db.at_campaigns.find({}):
    cid = str(camp["_id"])
    if camp.get("migrated_v2"):
        report["skipped_campaigns"] += 1
        continue
    rounds = list(db.at_rounds.find({"campaign_id": cid}).sort("order", 1))
    # make each round a template + backfill new fields
    for r in rounds:
        upd = {}
        for k, v in DEFAULTS.items():
            if k not in r or r.get(k) is None:
                upd[k] = v
        if not r.get("slug"):
            import re
            upd["slug"] = re.sub(r"[^a-z0-9]+", "-", (r.get("name") or "round").lower()).strip("-") or "round"
        upd["is_template"] = True
        upd["active"] = True
        db.at_rounds.update_one({"_id": r["_id"]}, {"$set": upd})
        report["rounds_templated"] += 1
    # copy campaign form fields onto first round if it has none
    if rounds and (camp.get("form_fields") and not (rounds[0].get("form_fields"))):
        db.at_rounds.update_one({"_id": rounds[0]["_id"]}, {"$set": {"form_fields": camp["form_fields"]}})
    # assign campaign questions to rounds by category (first matching round by order)
    unassigned = list(db.at_questions.find({"campaign_id": cid, "round_id": {"$exists": False}}))
    claimed = set()
    for r in rounds:
        quotas = r.get("category_quotas") or []
        cats = {q.get("category") for q in quotas} if quotas else None
        for q in unassigned:
            if q["_id"] in claimed:
                continue
            if cats is None or q.get("category") in cats:
                db.at_questions.update_one({"_id": q["_id"]}, {"$set": {"round_id": str(r["_id"])}})
                claimed.add(q["_id"])
                report["questions_assigned"] += 1
    # any still-unassigned questions -> attach to first round
    if rounds:
        for q in unassigned:
            if q["_id"] not in claimed:
                db.at_questions.update_one({"_id": q["_id"]}, {"$set": {"round_id": str(rounds[0]["_id"])}})
                claimed.add(q["_id"])
                report["questions_assigned"] += 1
    # set campaign round_ids + freeze marker
    rids = [str(r["_id"]) for r in rounds]
    db.at_campaigns.update_one({"_id": camp["_id"]},
                               {"$set": {"round_ids": rids, "migrated_v2": True}})
    report["campaigns"] += 1

# verification
tq = db.at_questions.count_documents({})
tq_round = db.at_questions.count_documents({"round_id": {"$exists": True}})
print("MIGRATION REPORT:", report)
print(f"questions total={tq}, with round_id={tq_round}")
print("campaigns with round_ids:", db.at_campaigns.count_documents({"round_ids": {"$exists": True}}))
print("round templates:", db.at_rounds.count_documents({"is_template": True}))
