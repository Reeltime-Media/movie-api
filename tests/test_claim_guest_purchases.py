"""Guest claim must not create duplicate pending Bakong intents for the user."""

import uuid

import pytest
from sqlalchemy.dialects import postgresql

from app.billing.ownership import STATUS_SUPERSEDED
from app.services.guest import claim_guest_purchases


class _RecordingDb:
    def __init__(self):
        self.stmts: list = []

    async def execute(self, stmt):
        self.stmts.append(stmt)

    def compiled(self):
        return [s.compile(dialect=postgresql.dialect()) for s in self.stmts]


@pytest.mark.asyncio
async def test_claim_noop_without_guest_id():
    db = _RecordingDb()
    await claim_guest_purchases(db, uuid.uuid4(), None)
    assert db.stmts == []


@pytest.mark.asyncio
async def test_claim_supersedes_conflicting_pending_bakong_before_reassign():
    """Login reassigns guest intents. Pending Bakong uniques are per user+product —
    a guest pending QR for a title the user already has pending must be
    superseded first or the UPDATE hits uq_pending_bakong_*."""
    db = _RecordingDb()
    user_id = uuid.uuid4()
    guest_id = "guest-token"

    await claim_guest_purchases(db, user_id, guest_id)

    compiled = db.compiled()
    sql = [str(c).lower() for c in compiled]
    params = [c.params for c in compiled]

    assert any("purchases" in s and "update" in s for s in sql)
    assert any("series_purchases" in s and "update" in s for s in sql)

    supersede_idxs = [
        i
        for i, (s, p) in enumerate(zip(sql, params, strict=True))
        if "payment_intents" in s
        and p.get("status") == STATUS_SUPERSEDED
        and p.get("method_1") == "bakong"
        and p.get("status_1") == "pending"
    ]
    assert supersede_idxs, "conflicting guest pending Bakong intents must be superseded"

    claim_idxs = [
        i
        for i, (s, p) in enumerate(zip(sql, params, strict=True))
        if "payment_intents" in s
        and p.get("status") != STATUS_SUPERSEDED
        and "user_id" in p
        and p.get("guest_id") is None
    ]
    assert claim_idxs, "remaining guest payment intents must still be claimed"
    assert supersede_idxs[0] < claim_idxs[0]
