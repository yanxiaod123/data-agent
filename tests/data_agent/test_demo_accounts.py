"""Demo upgrades must retain user-selected passwords, data and permissions."""

import json
import stat

from sqlalchemy import func, select

from data_agent.db import make_engine, sessions
from data_agent.identity.passwords import set_password, verify
from data_agent.models import Grant, LocalAccount, User
from scripts import demo


def test_prepare_provisions_private_logins_and_never_resets_existing_passwords(
    tmp_path, monkeypatch, capsys
):
    directory = tmp_path / "demo"
    monkeypatch.setattr(demo, "DIRECTORY", directory)
    monkeypatch.setattr(demo, "DB_URL", f"sqlite:///{directory / 'platform.sqlite'}")
    demo.prepare()
    logins = json.loads((directory / "logins.json").read_text())
    engine = make_engine(demo.DB_URL)
    factory = sessions(engine)
    with factory.begin() as db:
        accounts = db.scalars(select(LocalAccount)).all()
        assert len(accounts) == 4
        for role, login in logins.items():
            account = next(a for a in accounts if a.username == "demo." + role)
            assert verify(account.password_hash, login["password"])
        east = next(a for a in accounts if a.username == "demo.east")
        replacement = "personal password stays unchanged"
        set_password(db, db.get(User, east.user_id), east.username, replacement)
        encoded = east.password_hash
        grants = db.scalar(select(func.count()).select_from(Grant))
    manifest = (directory / "manifest.json").read_text()
    demo.prepare()
    with factory() as db:
        east = db.scalar(
            select(LocalAccount).where(LocalAccount.username == "demo.east")
        )
        assert east.password_hash == encoded and verify(east.password_hash, replacement)
        assert db.scalar(select(func.count()).select_from(Grant)) == grants
    assert (directory / "manifest.json").read_text() == manifest
    assert json.loads((directory / "logins.json").read_text()) == logins
    output = capsys.readouterr().out
    for login in logins.values():
        assert login["password"] not in output
    for filename in ["accounts.md", "logins.json", "sessions.json"]:
        assert stat.S_IMODE((directory / filename).stat().st_mode) == 0o600
    engine.dispose()
