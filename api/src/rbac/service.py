"""RBAC service"""

import unicodedata

from sqlalchemy import select, delete, func, text
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional, List
import uuid

from api.src.rbac.models import Permission, Role, RolePermission, UserRole
from api.src.rbac.schemas import (
    PermissionCreate, PermissionUpdate, RoleCreate, RoleUpdate,
    DEFAULT_PERMISSIONS, DEFAULT_ROLES,
)


async def get_permissions(db: AsyncSession) -> List[Permission]:
    result = await db.execute(select(Permission).order_by(Permission.module, Permission.name))
    return list(result.scalars().all())


async def get_permission_by_name(db: AsyncSession, name: str) -> Optional[Permission]:
    result = await db.execute(select(Permission).where(Permission.name == name))
    return result.scalar_one_or_none()


async def create_permission(db: AsyncSession, data: PermissionCreate) -> Permission:
    perm = Permission(**data.model_dump())
    db.add(perm)
    await db.commit()
    await db.refresh(perm)
    return perm


async def get_roles(db: AsyncSession, tenant_id: uuid.UUID) -> List[Role]:
    result = await db.execute(
        select(Role).order_by(Role.is_system.desc(), Role.name)
    )
    return list(result.scalars().all())


async def get_role(db: AsyncSession, role_id: uuid.UUID) -> Optional[Role]:
    result = await db.execute(select(Role).where(Role.id == role_id))
    return result.scalar_one_or_none()


async def create_role(db: AsyncSession, data: RoleCreate, tenant_id: uuid.UUID) -> Role:
    role = Role(name=data.name, description=data.description)
    db.add(role)
    await db.commit()
    await db.refresh(role)

    if data.permission_ids:
        for perm_id in data.permission_ids:
            rp = RolePermission(tenant_id=tenant_id, role_id=role.id, permission_id=perm_id)
            db.add(rp)
        await db.commit()

    return role


async def update_role(db: AsyncSession, role_id: uuid.UUID, data: RoleUpdate, tenant_id: uuid.UUID) -> Optional[Role]:
    role = await get_role(db, role_id)
    if not role:
        return None

    if data.name is not None:
        role.name = data.name
    if data.description is not None:
        role.description = data.description

    await db.commit()
    await db.refresh(role)

    if data.permission_ids is not None:
        await db.execute(
            delete(RolePermission).where(
                RolePermission.tenant_id == tenant_id,
                RolePermission.role_id == role_id
            )
        )
        for perm_id in data.permission_ids:
            rp = RolePermission(tenant_id=tenant_id, role_id=role_id, permission_id=perm_id)
            db.add(rp)
        await db.commit()

    return role


async def delete_role(db: AsyncSession, role_id: uuid.UUID) -> bool:
    role = await get_role(db, role_id)
    if not role:
        return False
    if role.is_system:
        return False
    await db.delete(role)
    await db.commit()
    return True


async def get_role_permissions(db: AsyncSession, role_id: uuid.UUID, tenant_id: uuid.UUID) -> List[Permission]:
    result = await db.execute(
        select(Permission).join(
            RolePermission, RolePermission.permission_id == Permission.id
        ).where(
            RolePermission.role_id == role_id,
            RolePermission.tenant_id == tenant_id
        )
    )
    return list(result.scalars().all())


async def set_role_permissions(db: AsyncSession, role_id: uuid.UUID, permission_ids: List[uuid.UUID], tenant_id: uuid.UUID) -> bool:
    """Toca solo lo que cambia: borrar todo y volver a cargarlo llenaba el historial de altas y bajas que no eran (11-14)."""
    del_rol = (RolePermission.tenant_id == tenant_id, RolePermission.role_id == role_id)
    antes = set((await db.execute(select(RolePermission.permission_id).where(*del_rol))).scalars().all())
    quedan = set(permission_ids)
    if antes - quedan:
        await db.execute(delete(RolePermission).where(*del_rol, RolePermission.permission_id.in_(antes - quedan)))
    db.add_all(RolePermission(tenant_id=tenant_id, role_id=role_id, permission_id=p) for p in quedan - antes)
    await db.commit()
    return True


async def assign_user_role(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID, role_id: uuid.UUID) -> bool:
    existing = await db.execute(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
            UserRole.role_id == role_id
        )
    )
    if existing.scalar_one_or_none():
        return False

    ur = UserRole(user_id=user_id, tenant_id=tenant_id, role_id=role_id)
    db.add(ur)
    await db.commit()
    return True


# users.rol es el texto que todavia miran muchos modulos (require_role, metas, sueldos). Tiene que decir lo mismo que los
# permisos: se deriva del rol asignado, no se escribe a mano.
_TEXTO_DE_ROL = {"administrador": "admin", "caja_y_tesoreria": "tesoreria", "contabilidad": "contador"}


def texto_de_rol(nombre: Optional[str]) -> str:
    plano = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().strip().lower().replace(" ", "_")
    return _TEXTO_DE_ROL.get(plano, plano)


async def buscar_rol(db: AsyncSession, role_id=None, texto: Optional[str] = None) -> Optional[Role]:
    roles = (await db.execute(select(Role))).scalars().all()
    if role_id:
        return next((r for r in roles if str(r.id) == str(role_id)), None)
    return next((r for r in roles if texto and texto_de_rol(r.name) == texto_de_rol(texto)), None)


async def sincronizar_texto_de_rol(db: AsyncSession, user_id, tenant_id) -> None:
    """Deja en users.rol el rol asignado; si tiene varios, el que mas permite. No confirma."""
    nombre = (await db.execute(
        select(Role.name).join(UserRole, UserRole.role_id == Role.id)
        .outerjoin(RolePermission, RolePermission.role_id == Role.id)
        .where(UserRole.user_id == user_id, UserRole.tenant_id == tenant_id)
        .group_by(Role.id, Role.name).order_by((Role.name == "Administrador").desc(), func.count(RolePermission.permission_id).desc(), Role.name).limit(1)
    )).scalar()
    if nombre:
        p = {"r": texto_de_rol(nombre), "u": str(user_id), "t": str(tenant_id)}
        await db.execute(text("UPDATE users SET rol = :r WHERE id = CAST(:u AS uuid) AND rol IS DISTINCT FROM 'super_admin'"), p)
        await db.execute(text("UPDATE user_tenants SET rol = :r WHERE user_id = CAST(:u AS uuid) AND tenant_id = CAST(:t AS uuid)"), p)


async def fijar_rol(db: AsyncSession, user_id, tenant_id, role: Role) -> None:
    """El usuario queda con ese rol y solo ese: permisos y texto. No confirma."""
    await db.execute(delete(UserRole).where(UserRole.user_id == user_id, UserRole.tenant_id == tenant_id))
    db.add(UserRole(user_id=user_id, tenant_id=tenant_id, role_id=role.id))
    await db.flush()
    await sincronizar_texto_de_rol(db, user_id, tenant_id)


async def remove_user_role(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID, role_id: uuid.UUID) -> bool:
    result = await db.execute(
        delete(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
            UserRole.role_id == role_id
        )
    )
    await db.commit()
    return result.rowcount > 0


async def get_user_roles(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID) -> List[dict]:
    from api.src.auth.models import User

    roles_list = []

    # 1. Resolver rol primario desde la tabla users
    try:
        user_res = await db.execute(select(User).where(User.id == user_id))
        user_obj = user_res.scalar_one_or_none()
        if user_obj:
            rol = (user_obj.rol or "").lower()
            if user_obj.is_superadmin or rol in ("admin", "administrador"):
                roles_list.extend([
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-admin", "role_name": "Administrador", "created_at": None},
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-gerente", "role_name": "Gerente", "created_at": None},
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-supervisor", "role_name": "Supervisor", "created_at": None},
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-finanzas", "role_name": "Finanzas", "created_at": None},
                ])
            elif rol == "gerente":
                roles_list.extend([
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-gerente", "role_name": "Gerente", "created_at": None},
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-supervisor", "role_name": "Supervisor", "created_at": None},
                ])
            elif rol == "supervisor":
                roles_list.append(
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-supervisor", "role_name": "Supervisor", "created_at": None}
                )
            elif rol == "cajero":
                roles_list.append(
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": "system-cajero", "role_name": "Cajero", "created_at": None}
                )
            elif rol:
                roles_list.append(
                    {"user_id": str(user_id), "tenant_id": str(tenant_id), "role_id": f"system-{rol}", "role_name": rol.capitalize(), "created_at": None}
                )
    except Exception:
        pass

    # 2. Complementar con tabla user_roles si existe
    try:
        result = await db.execute(
            select(UserRole, Role).join(Role, Role.id == UserRole.role_id).where(
                UserRole.user_id == user_id,
                UserRole.tenant_id == tenant_id
            )
        )
        for ur, role in result.all():
            if not any(r["role_name"] == role.name for r in roles_list):
                roles_list.append({
                    "user_id": str(ur.user_id),
                    "tenant_id": str(ur.tenant_id),
                    "role_id": str(role.id),
                    "role_name": role.name,
                    "created_at": ur.created_at,
                })
    except Exception:
        pass

    return roles_list


async def check_permission(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID, permission: str) -> bool:
    result = await db.execute(
        select(Permission).join(
            RolePermission, RolePermission.permission_id == Permission.id
        ).join(
            UserRole, UserRole.role_id == RolePermission.role_id
        ).where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
            Permission.name.in_([permission, *(p for p, otros in INCLUYE.items() if permission in otros)])
        ).limit(1)  # dos roles pueden dar el mismo permiso
    )
    if result.scalar_one_or_none():
        return True

    admin_role = await db.execute(
        select(Role).where(Role.name == "Administrador")
    )
    admin = admin_role.scalar_one_or_none()
    if admin:
        is_admin = await db.execute(
            select(UserRole).where(
                UserRole.user_id == user_id,
                UserRole.tenant_id == tenant_id,
                UserRole.role_id == admin.id
            )
        )
        if is_admin.scalar_one_or_none():
            return True

    return False


# El permiso de la izquierda ya incluye los de la derecha: el mismo derecho con el nombre que piden otras rutas y pantallas.
INCLUYE = {"price_lists:write": ("price_lists:manage", "price_lists:view", "products:edit_price")}


async def get_effective_permissions(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID) -> List[str]:
    """Todos los nombres de permiso que el usuario tiene de verdad, via
    cualquiera de sus roles RBAC -- usado por el frontend para decidir que
    mostrar en el menu y que rutas permitir, sin repetir un check_permission
    por cada item."""
    result = await db.execute(
        select(Permission.name).distinct().join(
            RolePermission, RolePermission.permission_id == Permission.id
        ).join(
            UserRole, UserRole.role_id == RolePermission.role_id
        ).where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
        )
    )
    propios = [row[0] for row in result.all()]
    return list(dict.fromkeys(propios + [x for p in propios for x in INCLUYE.get(p, ())]))


async def is_administrador(db: AsyncSession, user_id: uuid.UUID, tenant_id: uuid.UUID) -> bool:
    admin_role = await db.execute(select(Role).where(Role.name == "Administrador"))
    admin = admin_role.scalar_one_or_none()
    if not admin:
        return False
    is_admin = await db.execute(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.tenant_id == tenant_id,
            UserRole.role_id == admin.id,
        )
    )
    return is_admin.scalar_one_or_none() is not None


async def seed_default_roles(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    existing_perms = await db.execute(select(Permission).limit(1))
    if existing_perms.scalar_one_or_none():
        return

    perm_map = {}
    for name, desc, module in DEFAULT_PERMISSIONS:
        perm = Permission(name=name, description=desc, module=module)
        db.add(perm)
        await db.flush()
        perm_map[name] = perm.id

    for role_data in DEFAULT_ROLES:
        role = Role(
            name=role_data["name"],
            description=role_data["description"],
            is_system=role_data.get("is_system", False),
            is_default=role_data.get("is_default", False),
        )
        db.add(role)
        await db.flush()

        if "permissions" in role_data:
            for perm_name in role_data["permissions"]:
                if perm_name in perm_map:
                    rp = RolePermission(
                        tenant_id=tenant_id,
                        role_id=role.id,
                        permission_id=perm_map[perm_name]
                    )
                    db.add(rp)

    await db.commit()


async def get_role_with_permissions(db: AsyncSession, role_id: uuid.UUID, tenant_id: uuid.UUID) -> Optional[Role]:
    role = await get_role(db, role_id)
    if not role:
        return None
    perms = await get_role_permissions(db, role_id, tenant_id)
    role.permissions = perms
    return role