import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from api.src.auth.models import User
from api.src.products.models import Product, ProductCategory, ProductSection
from api.src.sales.models import Sale, SaleItem
from api.src.commissions.models import (
    CommissionRule,
    SalesCommission,
    SectionCommissionConfig,
    SectionCommissionMember,
)
from api.src.commissions.schemas import CommissionRuleCreate, CommissionRuleUpdate, SectionConfigUpsert
from api.src.commissions import service


@pytest_asyncio.fixture
async def comm_db():
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    tables = [
        User.__table__,
        ProductSection.__table__,
        ProductCategory.__table__,
        Product.__table__,
        Sale.__table__,
        SaleItem.__table__,
        CommissionRule.__table__,
        SalesCommission.__table__,
        SectionCommissionConfig.__table__,
        SectionCommissionMember.__table__,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: ProductSection.metadata.create_all(sync_conn, tables=tables))
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_section_goals_profitability_and_cashier_fixed_product(comm_db: AsyncSession):
    company_id = uuid.UUID("00000000-0000-0000-0000-000000000010")
    encargado = User(id=uuid.uuid4(), email="enc@test.py", password_hash="x", nombre="Encargado Carniceria", rol="vendedor")
    auxiliar = User(id=uuid.uuid4(), email="aux@test.py", password_hash="x", nombre="Auxiliar Carniceria", rol="vendedor")
    cajera = User(id=uuid.uuid4(), email="caj@test.py", password_hash="x", nombre="Cajera Telebingo", rol="cajero")
    comm_db.add_all([encargado, auxiliar, cajera])

    sec = ProductSection(id=uuid.uuid4(), company_id=company_id, nombre="Carniceria", orden=1, activo=True)
    cat = ProductCategory(id=uuid.uuid4(), company_id=company_id, section_id=sec.id, nombre="Cortes", activo=True)
    carne = Product(
        id=uuid.uuid4(), company_id=company_id, categoria_id=cat.id,
        sku="CAR-001", nombre="Costilla", precio_venta=Decimal("40000"), costo=Decimal("28000"), activo=True,
    )
    telebingo = Product(
        id=uuid.uuid4(), company_id=company_id, categoria_id=None,
        sku="TB-001", nombre="Telebingo Triple", precio_venta=Decimal("10000"), costo=Decimal("8000"), activo=True,
    )
    comm_db.add_all([sec, cat, carne, telebingo])
    await comm_db.flush()

    # 1) Configurar meta de seccion: 1.000.000 venta, 25% rentabilidad minima, reparto 60/40
    await service.upsert_section_config(
        comm_db,
        str(company_id),
        str(sec.id),
        SectionConfigUpsert(
            meta_venta=Decimal("1000000"),
            meta_rentabilidad_pct=Decimal("25"),
            escalas=[
                {"min_cumplimiento_pct": 80, "porcentaje_comision": 0.5},
                {"min_cumplimiento_pct": 100, "porcentaje_comision": 1.0},
            ],
            activo=True,
            members=[
                {"user_id": encargado.id, "rol_en_seccion": "Encargado", "porcentaje_reparto": Decimal("60")},
                {"user_id": auxiliar.id, "rol_en_seccion": "Auxiliar", "porcentaje_reparto": Decimal("40")},
            ],
        ),
    )

    periodo = service._current_periodo_py()
    now_utc = datetime.now(timezone.utc)

    # Venta confirmada de 1.000.000 en Carniceria (costo 700.000 => 30% rentabilidad >= 25%) + 3 Telebingo
    sale1 = Sale(
        id=uuid.uuid4(), company_id=company_id, numero="T-0001", fecha=now_utc,
        user_id=cajera.id, subtotal=Decimal("1030000"), total=Decimal("1030000"), estado="confirmado",
    )
    comm_db.add(sale1)
    await comm_db.flush()
    comm_db.add_all([
        SaleItem(
            sale_id=sale1.id, product_id=carne.id, descripcion="Costilla",
            cantidad=Decimal("25"), precio_unitario=Decimal("40000"), costo_unitario=Decimal("28000"),
            iva_tasa=Decimal("10"), iva_monto=Decimal("90909"), total=Decimal("1000000"),
        ),
        SaleItem(
            sale_id=sale1.id, product_id=telebingo.id, descripcion="Telebingo Triple",
            cantidad=Decimal("3"), precio_unitario=Decimal("10000"), costo_unitario=Decimal("8000"),
            iva_tasa=Decimal("0"), iva_monto=Decimal("0"), total=Decimal("30000"),
        ),
    ])
    await comm_db.flush()

    # Verificar tracking de seccion
    tracking = await service.get_sections_tracking(comm_db, str(company_id), periodo)
    sec_row = tracking["sections"][0]
    assert sec_row["venta_neta"] == 1000000.0
    assert sec_row["rentabilidad_pct"] == 30.0
    assert sec_row["cumplimiento_rentabilidad"] is True
    assert sec_row["tramo_comision_pct"] == 1.0
    assert sec_row["comision_total_estimada"] == 10000.0
    assert sec_row["members"][0]["monto_estimado"] == 6000.0
    assert sec_row["members"][1]["monto_estimado"] == 4000.0

    # Generar comisiones de seccion (idempotente)
    calc_sec = await service.calculate_section_commissions(comm_db, str(company_id), periodo)
    assert calc_sec["calculadas"] == 2
    assert calc_sec["monto_total_comisiones"] == 10000.0
    calc_sec_2 = await service.calculate_section_commissions(comm_db, str(company_id), periodo)
    assert calc_sec_2["calculadas"] == 0

    # 2) Regla fija por producto en caja: Telebingo = 2.000 Gs/u
    rule = await service.create_rule(
        comm_db,
        CommissionRuleCreate(
            company_id=company_id,
            nombre="Comision Telebingo",
            tipo="monto_fijo_producto",
            porcentaje=Decimal("0"),
            monto_fijo=Decimal("2000"),
            aplica_a="producto",
            producto_ids=[telebingo.id],
        ),
    )
    batch1 = await service.calculate_batch_commissions(comm_db, str(company_id))
    assert batch1["calculadas"] == 1
    assert batch1["monto_total_comisiones"] == 6000.0  # 3 * 2000

    # Modificar monto fijo a 3.000 y probar nueva venta + anulacion
    await service.update_rule(comm_db, str(rule["id"]), CommissionRuleUpdate(monto_fijo=Decimal("3000")))
    sale2 = Sale(
        id=uuid.uuid4(), company_id=company_id, numero="T-0002", fecha=now_utc,
        user_id=cajera.id, subtotal=Decimal("20000"), total=Decimal("20000"), estado="confirmado",
    )
    comm_db.add(sale2)
    await comm_db.flush()
    comm_db.add(
        SaleItem(
            sale_id=sale2.id, product_id=telebingo.id, descripcion="Telebingo Triple",
            cantidad=Decimal("2"), precio_unitario=Decimal("10000"), costo_unitario=Decimal("8000"),
            iva_tasa=Decimal("0"), iva_monto=Decimal("0"), total=Decimal("20000"),
        )
    )
    await comm_db.flush()
    batch2 = await service.calculate_batch_commissions(comm_db, str(company_id))
    assert batch2["calculadas"] == 1
    assert batch2["monto_total_comisiones"] == 6000.0  # 2 * 3000

    # Anular sale2 y verificar reversion automatica
    sale2.estado = "anulado"
    await comm_db.flush()
    batch3 = await service.calculate_batch_commissions(comm_db, str(company_id))
    assert batch3["anuladas"] == 1

    # Resumen de productos en caja: solo debe quedar sale1 (3 u., 6.000 Gs)
    cp_summary = await service.get_cashier_product_summary(comm_db, str(company_id), periodo)
    assert len(cp_summary) == 1
    assert cp_summary[0]["unidades"] == 3.0
    assert cp_summary[0]["total_comision"] == 6000.0

    # 3) Exportar a SueldOK
    exp = await service.export_commissions_to_sueldok(comm_db, str(company_id), periodo)
    assert exp["exportadas"] == 3  # 2 de seccion + 1 de telebingo
    assert exp["monto_total"] == 16000.0
