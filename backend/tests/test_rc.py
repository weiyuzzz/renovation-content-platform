from hashlib import sha256
from unittest.mock import Mock
import pytest
from app.history_check import reconcile
from app.version_bucket import verify


def test_history(tmp_path):
    records = [{"source_key": "001"}]
    (tmp_path / "file").write_bytes(b"evidence")
    row = dict(source_key="001", version=1, author="writer", reviewer="reviewer",
               reviewed_at="2026-11-10T11:00:00+08:00", status="published", video_key="video",
               files={"file": sha256(b"evidence").hexdigest()})
    assert reconcile(records, [row], tmp_path)["videos"] == 1
    for diff in [dict(version=2), dict(source_key="other"), dict(reviewer=None), dict(video_key=None),
                 dict(files={"../wrong": "1"}), dict(files={"file": "0"})]:
        with pytest.raises(ValueError):
            reconcile(records, [row | diff], tmp_path)
    with pytest.raises(ValueError):
        reconcile(records, [row, row], tmp_path)


def test_versioning():
    store = Mock(bucket="unit-test")
    store.s3.get_bucket_versioning.return_value = {}
    with pytest.raises(SystemExit):
        verify(store)
    store.s3.put_bucket_versioning.assert_not_called()
    store.s3.get_bucket_versioning.return_value = {"Status": "Enabled"}
    verify(store, enable=True)
    store.s3.put_bucket_versioning.assert_called_once()
