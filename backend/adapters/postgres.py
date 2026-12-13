"""PostgreSQL-compatible production storage adapter using SQLAlchemy Core/ORM."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.adapters.local import LocalStorageAdapter
from backend.models.domain import OptimizationDecision


Base = declarative_base()


class DecisionRow(Base):
    __tablename__ = "adastra_decisions"

    decision_id = Column(String(64), primary_key=True)
    case_id = Column(String(128), nullable=False, index=True)
    request_fingerprint = Column(String(64), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class AIUsageLedgerRow(Base):
    __tablename__ = "adastra_ai_usage_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    attempt_id = Column(String(64), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)
    created_at = Column(String(64), nullable=False)


class PostgresStorageAdapter(LocalStorageAdapter):
    """PostgreSQL-compatible adapter delegating decision/ledger persistence to SQLAlchemy."""

    def __init__(self, database_url: str, seed_demo: bool = False) -> None:
        super().__init__(db_path=":memory:", seed_demo=seed_demo)
        self._engine = create_engine(database_url, pool_pre_ping=True, future=True)
        self._session_factory = sessionmaker(bind=self._engine, expire_on_commit=False)
        Base.metadata.create_all(self._engine)

    def health_check(self) -> bool:
        try:
            with self._engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def save_decision(self, decision: OptimizationDecision) -> None:
        with self._session_factory() as session:
            existing = session.get(DecisionRow, decision.decision_id)
            if existing:
                existing.payload_json = decision.model_dump_json()
            else:
                session.add(
                    DecisionRow(
                        decision_id=decision.decision_id,
                        case_id=decision.case_id,
                        request_fingerprint=decision.request_fingerprint,
                        payload_json=decision.model_dump_json(),
                        created_at=decision.created_at,
                    )
                )
            session.commit()

    def get_decision(self, decision_id: str) -> OptimizationDecision | None:
        with self._session_factory() as session:
            row = session.get(DecisionRow, decision_id)
            if not row:
                return None
            return OptimizationDecision.model_validate_json(row.payload_json)

    def get_decision_by_fingerprint(self, fingerprint: str) -> OptimizationDecision | None:
        with self._session_factory() as session:
            row = (
                session.query(DecisionRow)
                .filter(DecisionRow.request_fingerprint == fingerprint)
                .order_by(DecisionRow.created_at.desc())
                .first()
            )
            if not row:
                return None
            return OptimizationDecision.model_validate_json(row.payload_json)

    def list_decisions(self, limit: int = 50) -> list[OptimizationDecision]:
        with self._session_factory() as session:
            rows = (
                session.query(DecisionRow)
                .order_by(DecisionRow.created_at.desc())
                .limit(limit)
                .all()
            )
            return [OptimizationDecision.model_validate_json(r.payload_json) for r in rows]

    def append_ai_usage(self, entry: dict[str, Any]) -> None:
        with self._session_factory() as session:
            session.add(
                AIUsageLedgerRow(
                    attempt_id=str(entry.get("attempt_id", "")),
                    payload_json=json.dumps(entry, ensure_ascii=False),
                    created_at=str(entry.get("timestamp_utc", "")),
                )
            )
            session.commit()

    def list_ai_usage(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = (
                session.query(AIUsageLedgerRow)
                .order_by(AIUsageLedgerRow.id.desc())
                .limit(limit)
                .all()
            )
            return [json.loads(r.payload_json) for r in rows]
