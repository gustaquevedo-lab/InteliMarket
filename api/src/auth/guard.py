"""Cierre por defecto: ninguna ruta atiende sin sesión salvo las listadas acá.

Se engancha como dependencia global en main.py. Antes cada endpoint tenía que
acordarse de pedir `require_auth`, y 143 no lo hacían (cuentas por cobrar,
precios, registro de administradores). Ahora olvidarse deja la ruta cerrada.

Para abrir una ruta a propósito: sumarla a RUTAS_PUBLICAS con el motivo.
"""

from fastapi import Request
from fastapi.requests import HTTPConnection
from fastapi.security.base import SecurityBase
from fastapi.security.utils import get_authorization_scheme_param
from fastapi.security import HTTPAuthorizationCredentials

from api.src.auth.middleware import get_current_user
from api.src.db import async_session_factory

# (método, path tal como lo declara el router: SIN el prefix de include_router,
# porque es lo que FastAPI deja en scope["route"].path). test_rutas_cerradas.py
# verifica que ninguna entrada coincida con más de un endpoint.
RUTAS_PUBLICAS: set[tuple[str, str]] = {
    # Estado del servicio
    ("GET", "/api/health"),
    ("GET", "/api/public/v1/health"),
    # Pantallas de inicio de sesión
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/refresh"),
    ("GET", "/v1/auth/pos-staff"),
    ("GET", "/v1/auth/pos-supervisors"),
    ("POST", "/api/v1/client-app/auth/login"),
    ("POST", "/api/v1/client-app/auth/register"),
    ("POST", "/api/v1/ecommerce/auth/login"),
    ("POST", "/api/v1/ecommerce/auth/register"),
    ("POST", "/api/v1/supplier-portal/auth/login"),
    ("POST", "/api/v1/intelientregas/driver/login"),
    # Avisos entrantes en uso (Meta, Evolution, Twilio, Bancard QR)
    ("GET", "/api/v1/whatsapp/webhook"),
    ("POST", "/api/v1/whatsapp/webhook"),
    ("POST", "/api/v1/whatsapp/webhook/evolution"),
    ("GET", "/api/v1/whatsapp/webhook/meta"),
    ("POST", "/api/v1/whatsapp/webhook/meta"),
    ("POST", "/api/v1/bancard-qr/callback"),
    # Validan su propia clave (X-API-Key / app_key)
    ("GET", "/api/v1/nemuha-connector/ticket/{numero_ticket}"),
    ("GET", "/epix/app/{app_key}"),
    # Pantallas sin usuario: verificador de precios, TV de carnicería, etiquetas
    ("GET", "/api/v1/kiosk/banners/active"),
    ("GET", "/api/v1/kiosk/branding"),
    ("GET", "/api/v1/kiosk/lookup"),
    ("GET", "/api/v1/supermer/butchery/tv-cuts"),
    ("GET", "/api/v1/label-printing/qz-certificate"),
    # Datos hechos para el público
    ("GET", "/api/v1/whatsapp/catalog-feed.csv"),
    ("GET", "/api/v1/ecommerce/catalog"),
    ("GET", "/api/v1/ecommerce/catalog/{product_id}"),
    ("GET", "/api/v1/ecommerce/categories"),
    ("GET", "/api/v1/client-app/loyalty/rewards"),
    ("GET", "/api/v1/retail/public/storefront/{slug}"),
    ("GET", "/api/v1/receipts/qr"),
    ("GET", "/api/v1/accounts-receivable/receipts/{payment_id}/verify"),
    # Instaladores
    *{
        ("GET", f"/download/{p}")
        for p in (
            "InteliMarket-POS-Sandbox.zip", "InteliMarket-POS-Windows.zip",
            "apk", "conteo-apk", "deposito-apk", "salon-apk", "supervisor-apk",
            "extra-conteo.apk", "extra-deposito.apk", "extra-salon.apk",
            "extra-supervisor.apk", "pos", "pos-sandbox", "sandbox", "windows",
        )
    },
}


def _usa_seguridad(dependant) -> bool:
    return any(isinstance(d.call, SecurityBase) or _usa_seguridad(d) for d in dependant.dependencies)


def tiene_auth_propia(route) -> bool:
    """True si la ruta ya pide credencial (ERP, app de clientes, proveedores...)."""
    return _usa_seguridad(route.dependant)


async def exigir_sesion(conn: HTTPConnection) -> None:
    if conn.scope["type"] != "http":
        return
    route = conn.scope["route"]
    if (conn.scope["method"], route.path) in RUTAS_PUBLICAS or tiene_auth_propia(route):
        return
    scheme, token = get_authorization_scheme_param(conn.headers.get("Authorization"))
    cred = HTTPAuthorizationCredentials(scheme=scheme, credentials=token) if scheme.lower() == "bearer" and token else None
    async with async_session_factory() as db:
        await get_current_user(Request(conn.scope), cred, db)
