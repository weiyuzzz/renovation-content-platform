from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr
import pytest
from sqlalchemy import select

from app.persistence import tables as db
from app.rotate_leads import rotate
from app.services.common import DomainError
from app.services.leads import Vault
from test_growth import growth
from test_lead_transfer import ROW, URL, workbook, preview, commit


def key():
    return Fernet.generate_key().decode()


def populate(growth):
    client, auth, _ = growth
    data = workbook(client, ROW)
    commit(client, auth, data, preview(client, auth, data)).raise_for_status()
    row, = client.get(URL).json()["items"]
    client.put(URL + "/" + row["id"], headers=auth, json=dict(
        staff="模拟跟进", stage="已联系", revision=1, valid=True)).raise_for_status()
    return client.app.state.settings, client.app.state.engine


def test_rotation_preserves_indexes_and_revokes_sessions(growth):
    settings, engine = populate(growth)
    original = settings.lead_key.get_secret_value()
    previous = settings
    with engine.connect() as conn:
        old = Vault(settings, conn)
        indexes = [old.digest(str(ROW[0])), old.digest("event:" + ROW[-1])]
    for generation in (1, 2):
        next_key = key()
        assert rotate(previous, next_key) == dict(generation=generation, profiles=1, followups=1)
        current = settings.model_copy(update={"lead_key": SecretStr(next_key)})
        with engine.connect() as conn:
            with pytest.raises(DomainError):
                Vault(previous, conn)
            vault = Vault(current, conn)
            assert vault.generation == generation
            assert conn.scalar(select(db.user_session.c.id)) is None
            assert conn.scalar(select(db.lead.c.phone_digest)) == vault.digest(str(ROW[0])) == indexes[0]
            ref = conn.scalar(select(db.external_ref.c.external_id).where(db.external_ref.c.provider == "lead_xlsx"))
            assert ref == vault.digest("event:" + ROW[-1]) == indexes[1]
            assert vault.open(conn.scalar(select(db.follow.c.details)))["staff"] == "模拟跟进"
            sealed = conn.scalar(select(db.lead.c.details))
            assert vault.open(sealed)["phone"] == str(ROW[0])
            with pytest.raises(InvalidToken):
                Fernet(original).decrypt(sealed)
            assert len([v for v in conn.scalars(select(db.lead_rotation.c.wrapped_index)) if v]) == 1
        previous = current


def test_failure_rolls_back_all_rows(growth):
    settings, engine = populate(growth)
    with engine.begin() as conn:
        before = conn.scalar(select(db.lead.c.details))
        conn.execute(db.follow.update().values(details="invalid"))
    with pytest.raises(DomainError):
        rotate(settings, key())
    with engine.connect() as conn:
        assert conn.scalar(select(db.lead.c.details)) == before
        assert not conn.scalar(select(db.lead_rotation.c.generation))
        assert conn.scalar(select(db.user_session.c.id))


def test_wrong_key_or_wrong_environment_refused(growth):
    settings, engine = populate(growth)
    with pytest.raises(ValueError):
        rotate(settings, settings.lead_key.get_secret_value())
    for changes in (dict(lead_key=SecretStr(key())), dict(environment="production"), dict(enable_mock_data=True)):
        with pytest.raises((ValueError, RuntimeError)):
            rotate(settings.model_copy(update=changes), key())
    with engine.connect() as conn:
        assert not conn.scalar(select(db.lead_rotation.c.generation))


def test_rotated_store_refuses_destructive_downgrade(growth):
    from alembic import command
    from alembic.config import Config
    from seeds.rehearsal import BACKEND

    settings, engine = populate(growth)
    new = key()
    rotate(settings, new)
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        with pytest.raises(RuntimeError, match="轮换前"):
            command.downgrade(config, "20261215_growth_ledger")
        current = settings.model_copy(update={"lead_key": SecretStr(new)})
        assert Vault(current, conn).generation == 1
