from contextlib import closing
from hashlib import sha256
import sqlite3

from cryptography.fernet import Fernet
import pytest

from seeds.trial_upgrade import DATABASE, upgrade
from test_account_workspace import login, workspace
from test_connection_trial import LAB


def test_upgrade_preserves_source_and_validates_key(workspace):
    client, password = workspace
    source = client.app.state.settings.directory
    target = source.parent / "upgraded"
    assert client.post(LAB + "/demo", headers=login(client, password), json={"confirmed": True}).status_code == 200
    client.app.state.engine.dispose()
    old = source / DATABASE
    checksum = sha256(old.read_bytes()).digest()
    key = source / "lead.key"
    original = key.read_bytes()
    key.write_bytes(Fernet.generate_key())
    with pytest.raises(ValueError):
        upgrade(source, target)
    assert not target.exists()
    key.write_bytes(original)
    media = source / "private"
    media.mkdir(exist_ok=True)
    (media / "example").write_bytes(b"sample")
    result = upgrade(source, target)
    assert result["script"] == result["sales_lead"] == 1
    assert (target / "private/example").read_bytes() == b"sample"
    assert (target / "lead.key").read_bytes() == original
    with closing(sqlite3.connect(target / DATABASE)) as conn:
        assert conn.execute("SELECT count(*) FROM user_session").fetchone()[0] == 0
    with pytest.raises(ValueError):
        upgrade(source, target)
    assert sha256(old.read_bytes()).digest() == checksum


def test_upgrade_rejects_symlink_journal_and_nested_target(workspace):
    client, _ = workspace
    source = client.app.state.settings.directory
    target = source.parent / "new"
    with pytest.raises(ValueError):
        upgrade(source, source / "test")
    (source / (DATABASE + "-journal")).touch()
    with pytest.raises(ValueError):
        upgrade(source, target)
    (source / (DATABASE + "-journal")).unlink()
    (source / "private").symlink_to(source, target_is_directory=True)
    with pytest.raises(ValueError):
        upgrade(source, target)
    assert not target.exists()


def test_restore_verifies_follow_history_without_touching_source(workspace):
    from seeds.trial_upgrade import verify_backup
    from app.services.common import DomainError

    client, password = workspace
    source = client.app.state.settings.directory
    assert client.post(LAB + "/demo", headers=login(client, password), json={"confirmed": True}).status_code == 200
    client.app.state.engine.dispose()
    checksum = sha256((source / DATABASE).read_bytes()).digest()
    assert verify_backup(source)["lead_follow"] == 1
    assert sha256((source / DATABASE).read_bytes()).digest() == checksum
    with closing(sqlite3.connect(source / DATABASE)) as conn:
        conn.execute("UPDATE lead_follow SET details='invalid'")
        conn.commit()
    with pytest.raises(DomainError, match="无法解密"):
        verify_backup(source)
