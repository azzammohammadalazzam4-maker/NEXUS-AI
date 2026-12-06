"""Persistent memory engine.

Memory is provider independent and local-first. Semantic search is optional: it
uses an explicitly configured embedding model and otherwise keyword search is
used, reporting ``mode="keyword"`` so callers never mistake it for semantics.
Encryption-at-rest for memory content is opt-in via ``NEXUS_MEMORY_ENCRYPTION``.
"""

from __future__ import annotations

import base64
import csv
import io
import json
import math
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, or_, select

from nexus.errors import NotFoundError, ValidationFailure
from nexus.storage.models import Memory
from nexus.utils import content_hash, new_id, utcnow

if TYPE_CHECKING:
    from nexus.services import Services

CATEGORIES = (
    "task",
    "conversation",
    "project_knowledge",
    "execution_history",
    "user_knowledge",
    "solution",
)


class MemoryEngine:
    def __init__(self, services: Services) -> None:
        self.services = services
        self._embedding: dict[str, tuple[str, str]] = {}  # capability -> (provider, model)

    # ------------------------------------------------------------------ CRUD
    def add(
        self,
        *,
        title: str,
        content: str,
        category: str = "user_knowledge",
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        source: str = "user",
        provenance: str = "",
        importance: float = 0.5,
        ttl_days: int | None = None,
        deduplicate: bool = True,
    ) -> dict[str, Any]:
        if category not in CATEGORIES:
            raise ValidationFailure(
                f"Unknown memory category '{category}'", details={"allowed": list(CATEGORIES)}
            )
        if not content.strip():
            raise ValidationFailure("Memory content must not be empty")
        digest = content_hash(content.strip().lower())
        with self.services.db.session() as session:
            if deduplicate:
                existing = session.scalar(
                    select(Memory).where(Memory.content_hash == digest, Memory.category == category)
                )
                if existing:
                    existing.updated_at = utcnow()
                    existing.importance = max(existing.importance, importance)
                    if tags:
                        existing.tags = sorted(set(existing.tags or []) | set(tags))
                    session.flush()
                    return self._serialize(existing)
            days = ttl_days if ttl_days is not None else self.services.settings.memory_default_ttl_days
            record = Memory(
                id=new_id("mem_"),
                category=category,
                title=title.strip()[:300] or content.strip()[:60],
                content=self._encode(content.strip()),
                content_hash=digest,
                tags=sorted({tag.strip() for tag in (tags or []) if tag.strip()}),
                meta=metadata or {},
                source=source,
                provenance=provenance,
                importance=max(0.0, min(1.0, importance)),
                expires_at=utcnow() + timedelta(days=days) if days else None,
            )
            session.add(record)
            session.flush()
            return self._serialize(record)

    def get(self, memory_id: str) -> dict[str, Any]:
        with self.services.db.session() as session:
            record = session.get(Memory, memory_id)
            if record is None:
                raise NotFoundError(f"Memory {memory_id} not found")
            return self._serialize(record)

    def delete(self, memory_id: str) -> None:
        with self.services.db.session() as session:
            record = session.get(Memory, memory_id)
            if record is None:
                raise NotFoundError(f"Memory {memory_id} not found")
            session.delete(record)
        self.services.audit("memory.delete", target=memory_id)

    # --------------------------------------------------------------- reading
    def list(
        self,
        *,
        category: str | None = None,
        limit: int = 50,
        offset: int = 0,
        include_expired: bool = False,
    ) -> dict[str, Any]:
        with self.services.db.session() as session:
            query = select(Memory)
            count_query = select(func.count(Memory.id))
            if category:
                query = query.where(Memory.category == category)
                count_query = count_query.where(Memory.category == category)
            if not include_expired:
                cutoff = utcnow()
                condition = or_(Memory.expires_at.is_(None), Memory.expires_at > cutoff)
                query = query.where(condition)
                count_query = count_query.where(condition)
            total = session.scalar(count_query) or 0
            rows = session.scalars(
                query.order_by(Memory.created_at.desc()).limit(limit).offset(offset)
            ).all()
            return {
                "total": total,
                "limit": limit,
                "offset": offset,
                "items": [self._serialize(row) for row in rows],
            }

    def search(
        self,
        query: str,
        *,
        category: str | None = None,
        tags: list[str] | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Keyword search (synchronous, no network access)."""
        return self._search(query, category=category, tags=tags, limit=limit, semantic=[])

    async def asearch(
        self,
        query: str,
        *,
        category: str | None = None,
        tags: list[str] | None = None,
        limit: int = 20,
        semantic: bool = False,
    ) -> dict[str, Any]:
        """Search that optionally adds embedding similarity when configured."""
        semantic_scores: list[tuple[float, Memory]] = []
        if semantic and self._embedding:
            candidates = self._candidates(query, category, tags)
            semantic_scores = await self._semantic_scores(query, candidates)
        return self._search(
            query, category=category, tags=tags, limit=limit, semantic=semantic_scores
        )

    def _candidates(
        self, query: str, category: str | None, tags: list[str] | None
    ) -> list[Memory]:
        with self.services.db.session() as session:
            statement = select(Memory)
            if category:
                statement = statement.where(Memory.category == category)
            cutoff = utcnow()
            statement = statement.where(or_(Memory.expires_at.is_(None), Memory.expires_at > cutoff))
            rows = session.scalars(statement.order_by(Memory.importance.desc())).all()
            return [row for row in rows if self._matches_tags(row, tags)]

    def _search(
        self,
        query: str,
        *,
        category: str | None,
        tags: list[str] | None,
        limit: int,
        semantic: list[tuple[float, Memory]],
    ) -> dict[str, Any]:
        if not query.strip():
            raise ValidationFailure("Search query must not be empty")
        items = self._candidates(query, category, tags)
        stripped = query.strip().lower()
        scored: list[tuple[float, Memory, str]] = []
        for row in items:
            content = self._decode(row.content)
            title_score = 2.0 if stripped in row.title.lower() else 0.0
            occurrences = content.lower().count(stripped)
            if title_score or occurrences:
                scored.append((title_score + occurrences + row.importance, row, "keyword"))
        mode = "keyword"
        if semantic:
            mode = "semantic"
            scored.extend((score, row, "semantic") for score, row in semantic)
        scored.sort(key=lambda entry: entry[0], reverse=True)
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for score, row, matched_by in scored:
            if row.id in seen:
                continue
            seen.add(row.id)
            payload = self._serialize(row)
            payload["score"] = round(score, 4)
            payload["matched_by"] = matched_by
            results.append(payload)
            if len(results) >= limit:
                break
        return {"mode": mode, "query": query, "count": len(results), "items": results}

    def _matches_tags(self, row: Memory, tags: list[str] | None) -> bool:
        if not tags:
            return True
        existing = {tag.lower() for tag in (row.tags or [])}
        return all(tag.lower() in existing for tag in tags)

    # ------------------------------------------------------------- embeddings
    def configure_embeddings(self, provider: str, model: str) -> None:
        self._embedding = {"default": (provider, model)}

    def _semantic_scores(self, query: str, items: list[Memory]) -> Any:
        return self._embed_and_score(query, items)

    async def _embed_and_score(
        self, query: str, items: list[Memory]
    ) -> list[tuple[float, Memory]]:
        if not self._embedding or not items:
            return []
        provider_name, model = self._embedding["default"]
        provider = self.services.provider_instance(provider_name)
        if provider is None:
            return []
        try:
            query_vector = (await provider.embed([query], model))[0]
            missing = [item for item in items if not item.embedding]
            if missing:
                vectors = await provider.embed([self._decode(item.content) for item in missing], model)
                for item, vector in zip(missing, vectors):
                    item.embedding = [round(value, 6) for value in vector]
        except (NotImplementedError, ValueError, Exception):
            return []
        results = [
            (self._cosine(query_vector, item.embedding or []), item)
            for item in items
            if item.embedding
        ]
        results.sort(key=lambda entry: entry[0], reverse=True)
        return results[:20]
    @staticmethod
    def _cosine(a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(y * y for y in b))
        if not norm_a or not norm_b:
            return 0.0
        return dot / (norm_a * norm_b)

    # -------------------------------------------------------- maintenance ops
    def cleanup_expired(self) -> int:
        with self.services.db.session() as session:
            expired = session.scalars(
                select(Memory).where(Memory.expires_at.is_not(None), Memory.expires_at < utcnow())
            ).all()
            count = len(expired)
            for record in expired:
                session.delete(record)
        return count

    def export(self, fmt: str = "json", category: str | None = None) -> str:
        data = self.list(category=category, limit=10_000, include_expired=True)
        records = []
        for item in data["items"]:
            item = dict(item)
            records.append(item)
        if fmt == "json":
            return json.dumps({"version": 1, "exported_at": utcnow().isoformat(), "items": records},
                              ensure_ascii=False, indent=2)
        if fmt == "csv":
            buffer = io.StringIO()
            writer = csv.DictWriter(
                buffer, fieldnames=["id", "category", "title", "content", "tags", "created_at"]
            )
            writer.writeheader()
            for item in records:
                writer.writerow(
                    {
                        "id": item["id"],
                        "category": item["category"],
                        "title": item["title"],
                        "content": item["content"],
                        "tags": ",".join(item["tags"]),
                        "created_at": item["created_at"],
                    }
                )
            return buffer.getvalue()
        raise ValidationFailure("Export format must be 'json' or 'csv'")

    def import_data(self, payload: str) -> dict[str, int]:
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValidationFailure("Import payload must be valid JSON") from exc
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValidationFailure("Import payload must contain an 'items' array")
        imported = 0
        for item in items:
            if not isinstance(item, dict) or not item.get("content"):
                continue
            self.add(
                title=str(item.get("title", ""))[:300],
                content=str(item["content"]),
                category=item.get("category", "user_knowledge")
                if item.get("category") in CATEGORIES
                else "user_knowledge",
                tags=list(item.get("tags") or []),
                metadata=item.get("metadata") or {},
                source=str(item.get("source", "import")),
                provenance=str(item.get("provenance", "")),
                importance=float(item.get("importance", 0.5)),
                deduplicate=True,
            )
            imported += 1
        return {"imported": imported, "total": len(items)}

    # ---------------------------------------------------------------- helpers
    def _encode(self, content: str) -> str:
        if self.services.settings.memory_encryption:
            return "enc:" + base64.b64encode(
                self.services.secrets._fernet.encrypt(content.encode("utf-8"))
            ).decode("ascii")
        return content

    def _decode(self, content: str) -> str:
        if content.startswith("enc:"):
            raw = base64.b64decode(content[4:])
            try:
                return self.services.secrets._fernet.decrypt(raw).decode("utf-8")
            except Exception:  # pragma: no cover - wrong key
                return "[undecryptable memory]"
        return content

    def _serialize(self, record: Memory) -> dict[str, Any]:
        return {
            "id": record.id,
            "category": record.category,
            "title": record.title,
            "content": self._decode(record.content),
            "tags": record.tags or [],
            "metadata": record.meta or {},
            "source": record.source,
            "provenance": record.provenance,
            "importance": record.importance,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "expires_at": record.expires_at,
        }
