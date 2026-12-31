import asyncio
import logging
from typing import Any, Optional

import certifi
from pymongo import DESCENDING, MongoClient, ReturnDocument

from backend.config import MONGODB_DB_NAME, MONGODB_URI
from backend.models import IncidentRecord, LogEntry

logger = logging.getLogger("sentinel.storage")


class IncidentStore:
    """MongoDB Atlas persistence with graceful in-memory fallback."""

    def __init__(self) -> None:
        self._client: Optional[MongoClient] = None
        self._db: Any = None
        self.mode: str = "memory"
        self.last_error: Optional[str] = None
        self._mem_incidents: dict[str, IncidentRecord] = {}
        self._mem_snapshots: dict[str, list[dict]] = {}
        self._mem_seq: int = 1000

    def connect_sync(self) -> None:
        if not MONGODB_URI:
            logger.warning("MONGODB_URI/MONGODB_URL unset; using in-memory incident storage.")
            self.mode = "memory"
            return

        try:
            client = MongoClient(
                MONGODB_URI,
                tlsCAFile=certifi.where(),
                serverSelectionTimeoutMS=4000,
                connectTimeoutMS=4000,
                socketTimeoutMS=6000,
            )
            client.admin.command("ping")
            db = client[MONGODB_DB_NAME]
            db.incidents.create_index("incident_id", unique=True)
            db.incidents.create_index([("opened_at", DESCENDING)])
            db.incidents.create_index("status")
            db.anomalous_log_snapshots.create_index("incident_id", unique=True)
            self._client = client
            self._db = db
            self.mode = "atlas"
            self.last_error = None
            logger.info("Connected to MongoDB Atlas database '%s'.", MONGODB_DB_NAME)
        except Exception as exc:
            self.mode = "memory"
            self.last_error = str(exc)
            logger.warning(
                "MongoDB Atlas unavailable (%s); falling back gracefully to in-memory storage.",
                exc,
            )

    async def connect(self) -> None:
        await asyncio.to_thread(self.connect_sync)

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass

    def _next_incident_id_sync(self) -> str:
        if self.mode == "atlas" and self._db is not None:
            try:
                doc = self._db.counters.find_one_and_update(
                    {"_id": "incident_seq"},
                    {"$inc": {"seq": 1}},
                    upsert=True,
                    return_document=ReturnDocument.AFTER,
                )
                seq = int(doc.get("seq", 1))
                return f"INC-{1000 + seq}"
            except Exception as exc:
                logger.warning("Atlas sequence error (%s); using local counter.", exc)
        self._mem_seq += 1
        return f"INC-{self._mem_seq}"

    async def next_incident_id(self) -> str:
        return await asyncio.to_thread(self._next_incident_id_sync)

    def _save_incident_sync(self, record: IncidentRecord) -> None:
        self._mem_incidents[record.incident_id] = record
        if self.mode == "atlas" and self._db is not None:
            try:
                payload = record.model_dump(mode="json")
                self._db.incidents.replace_one(
                    {"incident_id": record.incident_id},
                    payload,
                    upsert=True,
                )
            except Exception as exc:
                logger.warning("Failed to persist incident %s to Atlas: %s", record.incident_id, exc)

    async def save_incident(self, record: IncidentRecord) -> None:
        await asyncio.to_thread(self._save_incident_sync, record)

    def _save_snapshot_sync(self, incident_id: str, logs: list[LogEntry]) -> None:
        serialized = [log.model_dump(mode="json") for log in logs]
        self._mem_snapshots[incident_id] = serialized
        if self.mode == "atlas" and self._db is not None:
            try:
                self._db.anomalous_log_snapshots.replace_one(
                    {"incident_id": incident_id},
                    {"incident_id": incident_id, "logs": serialized},
                    upsert=True,
                )
            except Exception as exc:
                logger.warning("Failed to persist log snapshot for %s to Atlas: %s", incident_id, exc)

    async def save_log_snapshot(self, incident_id: str, logs: list[LogEntry]) -> None:
        await asyncio.to_thread(self._save_snapshot_sync, incident_id, logs)

    def _get_incident_sync(self, incident_id: str) -> Optional[IncidentRecord]:
        if incident_id in self._mem_incidents:
            return self._mem_incidents[incident_id]
        if self.mode == "atlas" and self._db is not None:
            try:
                doc = self._db.incidents.find_one({"incident_id": incident_id}, {"_id": 0})
                if doc:
                    rec = IncidentRecord.model_validate(doc)
                    self._mem_incidents[incident_id] = rec
                    return rec
            except Exception as exc:
                logger.warning("Failed to fetch incident %s from Atlas: %s", incident_id, exc)
        return None

    async def get_incident(self, incident_id: str) -> Optional[IncidentRecord]:
        return await asyncio.to_thread(self._get_incident_sync, incident_id)

    def _list_incidents_sync(
        self, status: Optional[str] = None, limit: int = 50
    ) -> list[IncidentRecord]:
        if self.mode == "atlas" and self._db is not None:
            try:
                query = {"status": status} if status else {}
                cursor = (
                    self._db.incidents.find(query, {"_id": 0})
                    .sort("opened_at", DESCENDING)
                    .limit(limit)
                )
                docs = list(cursor)
                records = [IncidentRecord.model_validate(doc) for doc in docs]
                for rec in records:
                    self._mem_incidents[rec.incident_id] = rec
                return records
            except Exception as exc:
                logger.warning("Failed to list incidents from Atlas (%s); using cache.", exc)

        items = list(self._mem_incidents.values())
        if status:
            items = [item for item in items if item.status == status]
        items.sort(key=lambda r: r.opened_at, reverse=True)
        return items[:limit]

    async def list_incidents(
        self, status: Optional[str] = None, limit: int = 50
    ) -> list[IncidentRecord]:
        return await asyncio.to_thread(self._list_incidents_sync, status, limit)

    def _find_similar_resolved_sync(
        self, services: list[str], limit: int = 2
    ) -> list[IncidentRecord]:
        resolved = self._list_incidents_sync(status="RESOLVED", limit=30)
        if not resolved:
            return []
        svc_set = set(services)
        scored: list[tuple[int, str, IncidentRecord]] = []
        for rec in resolved:
            score = 0
            if rec.trigger_service in svc_set:
                score += 2
            if rec.rca:
                if rec.rca.root_cause_service in svc_set:
                    score += 3
                overlap = svc_set.intersection(set(rec.rca.blast_radius))
                score += len(overlap)
            if score > 0:
                scored.append((score, rec.resolved_at or rec.opened_at, rec))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in scored[:limit]]

    async def find_similar_resolved(
        self, services: list[str], limit: int = 2
    ) -> list[IncidentRecord]:
        return await asyncio.to_thread(self._find_similar_resolved_sync, services, limit)
