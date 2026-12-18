"""Unit tests for verified QuestionAsset batch loading in MockTestService."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

from app.services.mock_test_service import _load_verified_assets_batch


def test_load_verified_assets_batch_returns_presigned_urls(monkeypatch):
    qid = uuid.uuid4()
    aid = uuid.uuid4()

    class FakeS3:
        def __init__(self):
            self.client = SimpleNamespace(
                generate_presigned_url=lambda _op, Params, ExpiresIn: (
                    f"https://signed.example.com/{Params['Bucket']}/{Params['Key']}?exp={ExpiresIn}"
                )
            )

    monkeypatch.setattr("app.storage.s3.get_s3_client", lambda: FakeS3())

    executed_sql = []

    class FakeDB:
        def execute(self, stmt, params):
            executed_sql.append((str(stmt), params))
            row = SimpleNamespace(
                question_id=qid,
                asset_id=aid,
                role="stem",
                display_order=1,
                s3_bucket="exam-prep-datalake-c259b675",
                s3_key="processed/assets/raw/asset.png",
            )
            return SimpleNamespace(fetchall=lambda: [row])

    res = _load_verified_assets_batch(FakeDB(), [qid])
    assert qid in res
    assert len(res[qid]) == 1
    assert res[qid][0].asset_id == aid
    assert res[qid][0].url.startswith("https://signed.example.com/")
    assert "qa.verification_status = 'verified'" in executed_sql[0][0]
