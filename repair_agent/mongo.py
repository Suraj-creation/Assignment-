"""MongoDB: call transcripts with the extracted JSON, and the agents' decision log."""

from datetime import UTC, datetime
from functools import lru_cache

from pymongo import MongoClient, ReturnDocument
from pymongo.database import Database

from .config import settings


@lru_cache
def db() -> Database:
    return MongoClient(settings().mongo_url, serverSelectionTimeoutMS=5000, tz_aware=True)[
        settings().mongo_db
    ]


def create_indexes() -> None:
    db().call_transcripts.create_index([("visit_id", 1), ("attempt", 1)])
    db().decision_logs.create_index([("sent_to_human", 1), ("case_status", 1), ("human.urgency", 1)])
    db().decision_logs.create_index("visit_id")


def reset() -> None:
    db().call_transcripts.delete_many({})
    db().decision_logs.delete_many({})


def save_transcript(document: dict) -> None:
    """One document per call. The call id is the key, so saving twice changes nothing."""
    db().call_transcripts.replace_one(
        {"_id": document["_id"]}, {**document, "saved_at": datetime.now(UTC)}, upsert=True
    )


def log_decision(
    *,
    log_id: str,
    visit: dict,
    agent: str,
    action: str,
    reason: str,
    human: dict | None = None,
    call_id: str | None = None,
) -> None:
    """Record a choice and its one-line reason. With `human`, it is also an open case."""
    document = {
        "visit_id": visit["id"],
        "customer": visit["customer"],
        "agent": agent,
        "action": action,
        "reason": reason,
        "sent_to_human": human is not None,
        "call_id": call_id,
        "created_at": datetime.now(UTC),
    }
    if human:
        document |= {"human": human, "case_status": "open"}
    # Insert only: replaying a step must not reopen a case that a person already closed.
    db().decision_logs.update_one({"_id": log_id}, {"$setOnInsert": document}, upsert=True)


def human_cases(status: str | None = "open", blocking: bool | None = None) -> list[dict]:
    """Cases sent to a human, urgent first ('high' sorts before 'normal')."""
    wanted: dict = {"sent_to_human": True}
    if status:
        wanted["case_status"] = status
    if blocking is not None:
        wanted["human.blocking"] = blocking
    return list(db().decision_logs.find(wanted).sort([("human.urgency", 1), ("created_at", 1)]))


def close_case(case_id: str, resolution: dict) -> dict | None:
    """Close an open case once. None if it does not exist or is already closed."""
    return db().decision_logs.find_one_and_update(
        {"_id": case_id, "case_status": "open"},
        {
            "$set": {
                "case_status": "resolved",
                "resolution": {**resolution, "at": datetime.now(UTC)},
            }
        },
        return_document=ReturnDocument.AFTER,
    )
