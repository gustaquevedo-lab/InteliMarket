import asyncio
import json
import logging
import os
import subprocess
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.backups.models import Backup
from api.src.config import settings

logger = logging.getLogger("intelimarket.backups")
ASUNCION_TZ = ZoneInfo("America/Asuncion")


def get_backup_dir() -> Path:
    configured = (settings.backup_dir or os.getenv("BACKUP_DIR") or "").strip()
    if configured:
        return Path(configured)
    return Path.home() / "backups-distribuidora"


# Compatibilidad con callers que referencian BACKUP_DIR directamente
BACKUP_DIR = get_backup_dir()


def _parse_database_url(database_url: str) -> dict:
    """Extrae host, puerto, usuario, clave y base de DATABASE_URL sin exponer la clave en CLI."""
    if not database_url:
        raise ValueError("DATABASE_URL inválida para respaldo")
    normalized = database_url.strip()
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://", "postgresql+psycopg://"):
        if normalized.startswith(prefix):
            normalized = "postgresql://" + normalized[len(prefix):]
            break
    parsed = urlsplit(normalized)
    if parsed.scheme not in ("postgresql", "postgres"):
        raise ValueError("DATABASE_URL inválida para respaldo")
    dbname = unquote(parsed.path.lstrip("/"))
    host = parsed.hostname
    if not host or not dbname:
        raise ValueError("DATABASE_URL inválida para respaldo")
    return {
        "host": host,
        "port": str(parsed.port or 5432),
        "user": unquote(parsed.username or "postgres"),
        "password": unquote(parsed.password or ""),
        "dbname": dbname,
    }


def _build_pg_env(pg_cfg: dict) -> dict:
    env = os.environ.copy()
    if pg_cfg.get("password"):
        env["PGPASSWORD"] = pg_cfg["password"]
    return env


def _build_pg_dump_args(pg_cfg: dict, schema_name: str, output_path: Path) -> list[str]:
    return [
        "pg_dump",
        "--format=custom",
        "--compress=6",
        "--no-owner",
        "--no-privileges",
        "--schema", schema_name,
        "-h", pg_cfg["host"],
        "-p", pg_cfg["port"],
        "-U", pg_cfg["user"],
        "-d", pg_cfg["dbname"],
        "-f", str(output_path),
    ]


def _sanitize_error(msg: str, password: str) -> str:
    cleaned = msg or ""
    if password:
        cleaned = cleaned.replace(password, "***")
    return cleaned[:2000]


def _sync_offsite(filepath: Path) -> Optional[str]:
    target = (settings.backup_offsite_target or "").strip()
    if not target:
        return None
    try:
        res = subprocess.run(
            ["rsync", "-az", "--timeout=60", str(filepath), target],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=600,
        )
        if res.returncode != 0:
            err = (res.stderr or "").strip()[:500]
            logger.error("Offsite backup rsync failed for %s: %s", filepath.name, err)
            return f"offsite_error: {err}"
        logger.info("Offsite backup synced: %s -> %s", filepath.name, target)
        return None
    except Exception as exc:
        logger.error("Offsite backup failed for %s: %s", filepath.name, exc)
        return f"offsite_error: {exc}"


def _notify_backup_failure(schema_name: str, error_msg: str, backup_dir: Path) -> None:
    ts = datetime.now(ASUNCION_TZ).isoformat()
    line = f"[{ts}] BACKUP FAILED schema={schema_name}: {error_msg}\n"
    logger.error(line.strip())
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        failures = backup_dir / "backup_failures.log"
        failures.touch(mode=0o600)
        failures.chmod(0o600)
        with failures.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except Exception as log_exc:
        logger.error("No se pudo escribir backup_failures.log: %s", log_exc)

    webhook = (settings.backup_alert_webhook or "").strip()
    if webhook:
        try:
            payload = json.dumps({
                "event": "backup_failed",
                "timestamp": ts,
                "schema_name": schema_name,
                "error": error_msg,
            }).encode("utf-8")
            req = urllib.request.Request(
                webhook,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception as hook_exc:
            logger.error("No se pudo enviar alerta webhook de backup: %s", hook_exc)


def _prepare_private_file(backup_dir: Path, path: Path) -> None:
    """Deja el directorio y el archivo accesibles solo para el dueño antes de volcar datos."""
    try:
        backup_dir.chmod(0o700)
    except OSError as exc:
        logger.warning("No se pudo restringir %s: %s", backup_dir, exc)
    path.touch(mode=0o600)
    path.chmod(0o600)


def _run_pg_dump_to_file(pg_cfg: dict, schema_name: str, part_path: Path, timeout: int) -> None:
    args = _build_pg_dump_args(pg_cfg, schema_name, part_path)
    env = _build_pg_env(pg_cfg)
    result = subprocess.run(
        args,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump failed: {(result.stderr or '').strip()}")
    if not part_path.exists() or part_path.stat().st_size == 0:
        raise RuntimeError("pg_dump generó un archivo vacío")


async def create_backup(
    db: AsyncSession,
    schema_name: str,
    tenant_id: Optional[str] = None,
    tenant_slug: Optional[str] = None,
    backup_type: str = "manual",
    notes: Optional[str] = None,
) -> Backup:
    backup_dir = get_backup_dir()
    backup_dir.mkdir(parents=True, exist_ok=True)

    now_py = datetime.now(ASUNCION_TZ)
    timestamp = now_py.strftime("%Y%m%d_%H%M%S")
    filename = f"backup_{schema_name}_{timestamp}.dump"
    filepath = backup_dir / filename
    part_path = backup_dir / f"{filename}.part"

    backup_record = Backup(
        tenant_id=tenant_id,
        tenant_slug=tenant_slug,
        schema_name=schema_name,
        filename=filename,
        file_size=0,
        status="pending",
        backup_type=backup_type,
        notes=notes,
        expires_at=now_py + timedelta(days=settings.backup_retention_days),
    )
    db.add(backup_record)
    await db.commit()
    await db.refresh(backup_record)

    password = ""
    try:
        pg_cfg = _parse_database_url(settings.database_url)
        password = pg_cfg.get("password", "")
        timeout = int(settings.backup_timeout_seconds or 1800)

        _prepare_private_file(backup_dir, part_path)
        await asyncio.to_thread(_run_pg_dump_to_file, pg_cfg, schema_name, part_path, timeout)
        part_path.replace(filepath)

        file_size = filepath.stat().st_size
        offsite_warn = await asyncio.to_thread(_sync_offsite, filepath)

        backup_record.status = "completed"
        backup_record.file_size = file_size
        backup_record.completed_at = datetime.now(ASUNCION_TZ)
        if offsite_warn:
            backup_record.notes = f"{notes or ''} | {offsite_warn}".strip(" |")
        logger.info("Backup completado: %s (%d bytes)", filepath, file_size)

    except Exception as e:
        safe_err = _sanitize_error(str(e), password)
        backup_record.status = "failed"
        backup_record.notes = safe_err
        if part_path.exists():
            part_path.unlink(missing_ok=True)
        if filepath.exists():
            filepath.unlink(missing_ok=True)
        _notify_backup_failure(schema_name, safe_err, backup_dir)

    await db.commit()
    await db.refresh(backup_record)
    return backup_record


async def list_backups(
    db: AsyncSession,
    tenant_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> list:
    query = select(Backup).order_by(Backup.created_at.desc()).limit(limit).offset(offset)
    if tenant_id:
        query = query.where(Backup.tenant_id == tenant_id)
    result = await db.execute(query)
    return result.scalars().all()


async def get_backup(db: AsyncSession, backup_id: str) -> Optional[Backup]:
    import uuid
    try:
        bid = uuid.UUID(backup_id)
    except ValueError:
        return None
    result = await db.execute(select(Backup).where(Backup.id == bid))
    return result.scalar_one_or_none()


async def delete_backup(db: AsyncSession, backup_id: str) -> bool:
    import uuid
    try:
        bid = uuid.UUID(backup_id)
    except ValueError:
        return False
    result = await db.execute(select(Backup).where(Backup.id == bid))
    backup = result.scalar_one_or_none()
    if not backup:
        return False

    filepath = get_backup_dir() / backup.filename
    if filepath.exists():
        filepath.unlink()

    await db.delete(backup)
    await db.commit()
    return True


async def cleanup_expired(db: AsyncSession) -> int:
    result = await db.execute(
        select(Backup).where(Backup.expires_at < datetime.now(ASUNCION_TZ))
    )
    expired = result.scalars().all()
    backup_dir = get_backup_dir()
    # .part abandonados: el proceso se reinicio a mitad de un volcado
    limite = datetime.now().timestamp() - 86400
    for part in backup_dir.glob("*.dump.part"):
        if part.stat().st_mtime < limite:
            part.unlink(missing_ok=True)
    count = 0
    for backup in expired:
        filepath = backup_dir / backup.filename
        if filepath.exists():
            filepath.unlink()
        await db.delete(backup)
        count += 1
    if count > 0:
        await db.commit()
    return count
