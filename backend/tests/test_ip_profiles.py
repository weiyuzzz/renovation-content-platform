import pytest
from sqlalchemy import create_engine, insert

from app.persistence import tables as db
from app.services import ip_profiles
from app.services.common import Actor, DomainError


def test_ip_profile_reads_enforce_namespace_and_role():
    engine = create_engine("sqlite://")
    db.metadata.create_all(engine)
    values = {
        "positioning": "Positioning", "voice": "Voice", "audience": "Audience",
        "avoid_topics": [], "must_topics": [], "status": "active",
    }
    actor = Actor("author", frozenset({"author"}), frozenset({"real-one", "mock"}), None)
    mock_owner = Actor("owner", frozenset({"owner"}), frozenset(), "mock-dataset")
    unprivileged = Actor("observer", frozenset({"observer"}), frozenset({"real-one"}), None)
    try:
        with engine.begin() as connection:
            connection.execute(insert(db.ip), [
                dict(values, id="real-one", canonical_name="Real one", seed_namespace=None),
                dict(values, id="real-two", canonical_name="Real two", seed_namespace=None),
                dict(values, id="mock", canonical_name="Mock", seed_namespace="mock-dataset"),
            ])
            connection.execute(insert(db.platform_account), [
                {"id": "real-account", "ip_id": "real-one", "platform": "douyin", "handle": "real",
                 "active": True, "seed_namespace": None},
                {"id": "cross-account", "ip_id": "real-one", "platform": "douyin", "handle": "cross",
                 "active": True, "seed_namespace": "mock-dataset"},
            ])
            [real] = ip_profiles.list_profiles(connection, actor)
            assert real["id"] == "real-one"
            assert real["douyin_handle"] == "real"
            assert real["script_count"] == real["published_count"] == 0
            assert ip_profiles.get_profile(connection, actor, "real-one") == real
            for outside in ("real-two", "mock"):
                with pytest.raises(DomainError) as error:
                    ip_profiles.get_profile(connection, actor, outside)
                assert (error.value.status, error.value.code) == (404, "PROFILE_NOT_FOUND")
            assert [row["id"] for row in ip_profiles.list_profiles(connection, mock_owner)] == ["mock"]
            assert ip_profiles.list_profiles(connection, unprivileged) == []
    finally:
        engine.dispose()
