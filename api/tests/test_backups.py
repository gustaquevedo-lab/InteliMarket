"""Tests for backup service (rule 11-15 / task 0.2)."""
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from api.src.backups import service


def test_parse_database_url_asyncpg_with_encoded_password():
    cfg = service._parse_database_url(
        "postgresql+asyncpg://intelimarket:p%40ss%23word@127.0.0.1:5432/intelimarket"
    )
    assert cfg == {
        "host": "127.0.0.1",
        "port": "5432",
        "user": "intelimarket",
        "password": "p@ss#word",
        "dbname": "intelimarket",
    }


def test_build_pg_dump_args_excludes_password_and_streams_to_file(tmp_path):
    cfg = {
        "host": "127.0.0.1",
        "port": "5432",
        "user": "intelimarket",
        "password": "super-secret-password",
        "dbname": "intelimarket",
    }
    out = tmp_path / "backup_public.dump.part"
    args = service._build_pg_dump_args(cfg, "public", out)
    env = service._build_pg_env(cfg)

    assert args[0] == "pg_dump"
    assert "--format=custom" in args
    assert "--schema" in args and "public" in args
    assert "-f" in args and str(out) in args
    assert all("super-secret-password" not in a for a in args)
    assert env["PGPASSWORD"] == "super-secret-password"


def test_default_backup_dir_is_outside_tmp(monkeypatch):
    monkeypatch.setattr(service.settings, "backup_dir", "")
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    backup_dir = service.get_backup_dir()
    assert not str(backup_dir).startswith("/tmp")


@pytest.mark.asyncio
async def test_create_backup_success_writes_completed_record(tmp_path, monkeypatch):
    monkeypatch.setattr(service.settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(
        service.settings,
        "database_url",
        "postgresql+asyncpg://u:pw@127.0.0.1:5432/db",
    )
    monkeypatch.setattr(service.settings, "backup_offsite_target", "")

    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    def fake_run(args, **kwargs):
        out_file = Path(args[args.index("-f") + 1])
        out_file.write_bytes(b"PGDMP-test-bytes")
        res = MagicMock()
        res.returncode = 0
        res.stderr = ""
        return res

    with patch.object(service.subprocess, "run", side_effect=fake_run):
        record = await service.create_backup(db, schema_name="public")

    assert record.status == "completed"
    assert record.file_size == len(b"PGDMP-test-bytes")
    assert record.filename.endswith(".dump")
    assert (tmp_path / record.filename).exists()
    assert not (tmp_path / f"{record.filename}.part").exists()
    assert db.commit.await_count >= 2


@pytest.mark.asyncio
async def test_create_backup_failure_marks_failed_and_logs_alert(tmp_path, monkeypatch):
    monkeypatch.setattr(service.settings, "backup_dir", str(tmp_path))
    monkeypatch.setattr(
        service.settings,
        "database_url",
        "postgresql+asyncpg://u:secretpw@127.0.0.1:5432/db",
    )
    monkeypatch.setattr(service.settings, "backup_alert_webhook", "")

    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()

    def fake_run(args, **kwargs):
        out_file = Path(args[args.index("-f") + 1])
        out_file.write_bytes(b"partial")
        res = MagicMock()
        res.returncode = 1
        res.stderr = "connection refused for secretpw"
        return res

    with patch.object(service.subprocess, "run", side_effect=fake_run):
        record = await service.create_backup(db, schema_name="public")

    assert record.status == "failed"
    assert "secretpw" not in (record.notes or "")
    assert not (tmp_path / record.filename).exists()
    assert not (tmp_path / f"{record.filename}.part").exists()
    alert_log = tmp_path / "backup_failures.log"
    assert alert_log.exists()
    assert "BACKUP FAILED" in alert_log.read_text(encoding="utf-8")
    assert "secretpw" not in alert_log.read_text(encoding="utf-8")
