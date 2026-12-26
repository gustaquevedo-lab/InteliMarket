"""Ensayo completo contra la COPIA (puerto 5455). Sin red externa."""
import os, sys, socket, asyncio, uuid, json, traceback
os.environ.update(DATABASE_URL="postgresql+asyncpg://intelimarket@127.0.0.1:5455/intelimarket", JWT_SECRET_KEY="ensayo-"+"x"*40,
    APP_SECRET_KEY="ensayo-"+"y"*40, APP_ENV="development", APP_DEBUG="false", REDIS_URL="redis://127.0.0.1:1/0", GEMINI_API_KEY="", SUELDOK_API_KEY="")
_c = socket.socket.connect
def con(self, a):
    if isinstance(a, tuple) and a[:2] != ("127.0.0.1", 5455): raise OSError(f"ensayo: red bloqueada {a}")
    return _c(self, a)
socket.socket.connect = con
_g = socket.getaddrinfo
def gai(h, *a, **k):
    if h not in ("127.0.0.1", None): raise OSError(f"ensayo: red bloqueada {h}")
    return _g(h, *a, **k)
socket.getaddrinfo = gai
sys.path.insert(0, ".")
import logging; logging.basicConfig(level=logging.ERROR)
import httpx
from sqlalchemy import text
from api.src.main import app
from api.src.db import async_session_factory as S
from api.src.auth.middleware import get_current_user, require_auth
CID="00000000-0000-0000-0000-000000000010"; TID="00000000-0000-0000-0000-000000000001"; WH="7e15823c-05dd-5a99-95f5-c2abc39b145e"
act={}
async def quien(): return dict(act)
app.dependency_overrides[get_current_user]=quien
if require_auth is not get_current_user: app.dependency_overrides[require_auth]=quien
R=[]
def ok(n, cond, det=""): R.append(bool(cond)); print(("OK   " if cond else "FALLA"), n, "" if cond else str(det)[:420])
async def q(sql, **p):
    async with S() as db:
        r=await db.execute(text(sql),p); rows=r.fetchall() if r.returns_rows else []; await db.commit(); return rows
U={}
def como(k): act.clear(); act.update(U[k])
async def main():
    assert "5455" in os.environ["DATABASE_URL"]
    await q("UPDATE customers SET telefono=NULL,email=NULL"); await q("UPDATE users SET telefono=NULL")
    for t in ("webhook_deliveries","whatsapp_configs","integration_configs","intelifact_configs","sueldok_sync_config","payment_integration_configs"): await q(f"DELETE FROM {t}")
    for k,rol in (("vend","vendedor"),("sup","supervisor"),("ger","gerente_comercial"),("adm","admin")):
        r=(await q("SELECT id,rol,is_superadmin FROM users WHERE rol=:r AND activo ORDER BY id LIMIT 1",r=rol))[0]
        U[k]=dict(id=str(r[0]),sub=str(r[0]),rol=r[1],is_superadmin=bool(r[2]),tenant_id=TID,company_id=CID)
    r=(await q("SELECT id FROM users WHERE rol='vendedor' AND activo ORDER BY id OFFSET 1 LIMIT 1"))[0]
    U["cob"]=dict(U["vend"],id=str(r[0]),sub=str(r[0]))
    prods=[str(x[0]) for x in await q("SELECT p.id FROM products p JOIN stock s ON s.product_id=p.id WHERE s.warehouse_id=:w AND s.cantidad>2000 AND p.activo AND p.costo_promedio>0 AND p.iva_tasa=10 ORDER BY s.cantidad DESC LIMIT 2",w=WH)]
    cl=[str(x[0]) for x in await q("SELECT c.id FROM customers c JOIN credit_accounts a ON a.customer_id=c.id WHERE c.company_id=:c AND c.activo AND a.activo AND a.tipo_credito='N' AND a.saldo_utilizado=0 AND NOT EXISTS(SELECT 1 FROM accounts_receivable r WHERE r.customer_id=c.id AND r.saldo_pendiente>0) ORDER BY c.id LIMIT 3",c=CID)]
    await q("UPDATE credit_accounts SET limite_credito=5000000,saldo_disponible=5000000,dias_plazo=30,facturas_permitidas=5 WHERE customer_id=ANY(CAST(:x AS uuid[]))",x=cl[:1])
    await q("UPDATE credit_accounts SET limite_credito=1,saldo_disponible=1,dias_plazo=30,facturas_permitidas=5 WHERE customer_id=ANY(CAST(:x AS uuid[]))",x=cl[1:2])
    hoy=(await q("SELECT (now() AT TIME ZONE 'America/Asuncion')::date"))[0][0]; H=str(hoy)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,raise_app_exceptions=False),base_url="http://e") as h:
        async def ped(cli,cond,cant=10,plazo=None):
            return await h.post("/api/v1/sales-orders",json=dict(company_id=CID,warehouse_id=WH,customer_id=cli,condicion=cond,plazo_dias=plazo,items=[dict(product_id=p,cantidad=cant) for p in prods]))
        # 1. credito retenido
        como("vend"); r=await ped(cl[1],"credito"); o=r.json(); ok("pedido a credito sobre el limite se crea",r.status_code==201,r.text)
        ok("queda retenido",o.get("estado")=="pendiente_aprobacion",o)
        a=await h.post(f"/api/v1/sales-orders/{o['id']}/status?estado=aprobado"); b=await h.post(f"/api/v1/sales-orders/{o['id']}/approve")
        if a.status_code==405: a=await h.patch(f"/api/v1/sales-orders/{o['id']}/status?estado=aprobado")
        ok("vendedor NO aprueba por estado",a.status_code==403,(a.status_code,a.text)); ok("vendedor NO aprueba por approve",b.status_code==403,(b.status_code,b.text))
        nivel=(await q("SELECT nivel_requerido,monto FROM credit_approval_requests WHERE order_id=:o",o=o["id"])); print("     nivel requerido/monto:",[tuple(map(str,x)) for x in nivel])
        como("adm"); b=await h.post(f"/api/v1/sales-orders/{o['id']}/approve"); ok("director lo aprueba y queda registrado",b.status_code==200 and b.json()["estado"]=="aprobado" and b.json().get("aprobado_por"),b.text)
        # 2. carga: credito + contado
        como("vend"); r1=await ped(cl[0],"credito",10,15); r2=await ped(cl[2],"contado"); ok("pedidos normales",r1.status_code==201 and r2.status_code==201,r1.text+r2.text); o1,o2=r1.json(),r2.json()
        print("     estados:",o1.get("estado"),o2.get("estado"),"totales:",o1.get("total"),o2.get("total"))
        como("adm")
        for x in (o1,o2):
            e=(await h.get(f"/api/v1/sales-orders/{x['id']}")).json()["estado"]
            for paso in {"borrador":("pendiente_aprobacion","aprobado"),"pendiente_aprobacion":("aprobado",)}.get(e,()):
                y=await h.post(f"/api/v1/sales-orders/{x['id']}/status?estado={paso}")
                if y.status_code==405: y=await h.patch(f"/api/v1/sales-orders/{x['id']}/status?estado={paso}")
                ok(f"pedido pasa a {paso}",y.status_code==200,y.text)
        P="/api/v1/viajes" if any(getattr(x,"path","")=="/api/v1/viajes/trips" for x in app.routes) or True else ""
        paths=app.openapi()["paths"]; vj=[p for p in paths if "/viajes" in p]; base=min((p for p in vj if "post" in paths[p] and "vehicle" not in p),key=len)
        veh=(await q("SELECT patente FROM trip_vehicles WHERE company_id=:c LIMIT 1",c=CID)); pat=veh[0][0] if veh else "AAA111"
        cuerpo=dict(company_id=CID,cobrador_id=U["cob"]["id"],patente=pat,fecha=H,despachante_id=U["sup"]["id"],warehouse_id=WH,punto_emision="001")
        como("vend"); r=await h.post(base,json=cuerpo); ok("vendedor NO arma cargas",r.status_code==403,(r.status_code,r.text))
        como("sup"); r=await h.post(base,json=cuerpo); ok("supervisor arma la carga",r.status_code in(200,201),r.text); t=r.json()["id"]
        f=lambda s: next(p for p in vj if p.endswith(s))
        def met(p): return next(m for m in ("post","put","patch") if m in paths[p]).upper()
        r=await h.request(met(f("/stops")),f("/stops").replace("{trip_id}",t),params=dict(company_id=CID),json=dict(stops=[dict(sales_order_id=x["id"],customer_id=x["customer_id"],orden_visita=i+1) for i,x in enumerate((o1,o2))])); ok("asigna paradas",r.status_code==200,r.text)
        def met(p): return next(m for m in ("post","put","patch") if m in paths[p]).upper()
        st0=(await q("SELECT cantidad FROM stock WHERE warehouse_id=:w AND product_id=:p",w=WH,p=prods[0]))[0][0]
        fp=[p for p in vj if "invoice" in p or "factur" in p][0]
        cp=[p for p in vj if "confirm" in p and "stop" not in p][0]
        r=await h.request(met(fp),fp.replace("{trip_id}",t),params=dict(company_id=CID),json=dict(punto_emision="001",emitir_sifen=False,abrir_caja=True)); ok("factura la carga",r.status_code==200,(r.status_code,r.text)); print("     ",r.text[:300])
        vs=await q("SELECT id,numero,total,condicion,fecha_vencimiento-CAST(fecha AT TIME ZONE 'America/Asuncion' AS date),route_session_id,estado FROM sales WHERE trip_id=:t ORDER BY condicion",t=t) if (await q("SELECT 1 FROM information_schema.columns WHERE table_name='sales' AND column_name='fecha_vencimiento'")) else await q("SELECT id,numero,total,condicion,NULL,route_session_id,estado FROM sales WHERE trip_id=:t ORDER BY condicion",t=t)
        ok("2 facturas en la carga",len(vs)==2,vs)
        ar=await q("SELECT r.fecha_vencimiento,r.saldo_pendiente FROM accounts_receivable r JOIN sales s ON s.id=r.sale_id WHERE s.trip_id=:t",t=t); ok("vence a los 15 dias pedidos",len(ar)==1 and str(ar[0][0])[:10]==str(hoy+__import__('datetime').timedelta(days=15)),ar)
        st1=(await q("SELECT cantidad FROM stock WHERE warehouse_id=:w AND product_id=:p",w=WH,p=prods[0]))[0][0]; ok("stock baja 20 una sola vez",st0-st1==20,(st0,st1))
        g=await q("SELECT count(DISTINCT doc_id) FROM general_ledger_entries WHERE doc_tipo='venta'"); ok("asiento de cada factura",g[0][0]==2,(g,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
        # 3. entrega parcial
        r=await h.request(met(cp),cp.replace("{trip_id}",t),params=dict(company_id=CID)); ok("confirma la carga",r.status_code==200,r.text)
        ks=[p for p in vj if "salida" in p][0]; como("cob"); r=await h.request(met(ks),ks.replace("{trip_id}",t),params=dict(company_id=CID),json=dict(km_salida=100)); print("     salida:",r.status_code,r.text[:140])
        sp=[p for p in vj if "stop" in p and "confirm" in p][0]
        for s in await q("SELECT id,sales_order_id FROM trip_stops WHERE trip_id=:t ORDER BY orden_visita",t=t):
            its=await q("SELECT id,cantidad_asignada FROM trip_stop_items WHERE stop_id=:s",s=s[0]); rech=2 if str(s[1])==o2["id"] else 0
            r=await h.request(met(sp),sp.replace("{stop_id}",str(s[0])).replace("{trip_id}",t),params=dict(company_id=CID),json=dict(firmado=True,items=[dict(stop_item_id=str(i[0]),cantidad_entregada=float(i[1])-rech,cantidad_rechazada=rech,cantidad_faltante=0) for i in its])); ok("cobrador confirma su entrega"+(" con rechazo" if rech else ""),r.status_code==200,(r.status_code,r.text))
        d=await q("SELECT r.id,r.estado,r.total FROM returns r JOIN sales s ON s.id=r.sale_id WHERE s.trip_id=:t",t=t); ok("rechazo genera devolucion aprobada",len(d)>=1 and all(x[1]=="aprobado" for x in d),d); dev=sum(int(x[2]) for x in d)
        # 4. caja
        sid=str(vs[0][5]) if vs and vs[0][5] else None; cont=sum(int(v[2]) for v in vs if v[3]!="credito")-dev
        ok("caja abierta por la carga",sid,vs)
        if sid:
            det=(await h.get(f"/api/v1/distribuidora/route-sessions/{sid}")); print("     caja:",det.status_code,{k:v for k,v in det.json().items() if "esper" in k or "rendir" in k})
            como("sup"); r=await h.post(f"/api/v1/distribuidora/route-sessions/{sid}/close",json=dict(efectivo_declarado=cont-1000)); ok("cierre de caja con faltante 1.000",r.status_code==200,(r.status_code,r.text))
            if r.status_code==200:
                L=r.json(); print("     esperado/declarado/diferencia:",L.get("efectivo_esperado"),L.get("efectivo_declarado"),L.get("diferencia"))
                r=await h.post(f"/api/v1/distribuidora/route-liquidations/{L['id']}/authorize"); ok("quien cerro NO autoriza su faltante",r.status_code==403,(r.status_code,r.text))
                como("ger")
                if r.status_code!=200: r=await h.post(f"/api/v1/distribuidora/route-liquidations/{L['id']}/authorize")
                ok("gerente autoriza",r.status_code==200,(r.status_code,r.text))
                m=await q("SELECT tipo,signo,monto FROM employee_account_movements WHERE route_session_id=:s",s=sid); ok("faltante a cuenta del cobrador",[(x[0],x[1],int(x[2])) for x in m]==[("faltante","debito",1000)],m)
                m=await q("SELECT a.codigo_legacy,e.tipo,e.monto FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_tipo='cierre_caja'"); ok("asiento del cierre",m,await q("SELECT doc_tipo,motivo FROM accounting_pending")); print("     ",[(x[0],x[1],int(x[2])) for x in m])
                m=await q("SELECT sum(CASE WHEN e.tipo='debe' THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE a.codigo_legacy='1127' AND e.origen_legacy='intelimarket'"); ok("mercaderia en transito queda en 0",m[0][0]==0,m)
        # 5. cobro y anulacion
        como("adm"); arid=await q("SELECT r.id,r.customer_id,r.saldo_pendiente FROM accounts_receivable r JOIN sales s ON s.id=r.sale_id WHERE s.trip_id=:t",t=t)
        if arid:
            sch=app.openapi(); ref=paths["/api/v1/companies/{company_id}/accounts-receivable/payments"]["post"]["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]; props=sch["components"]["schemas"][ref]; print("     cobro pide:",props.get("required"),list(props["properties"])[:16])
            c={"customer_id":str(arid[0][1]),"forma_pago":"efectivo","monto_total":40000,"monto":40000,"fecha":H,"allocations":[{"accounts_receivable_id":str(arid[0][0]),"receivable_id":str(arid[0][0]),"monto":40000}]}
            r=await h.post(f"/api/v1/companies/{CID}/accounts-receivable/payments",json=c); ok("cobro 40.000",r.status_code in(200,201),(r.status_code,r.text))
            n=await q("SELECT id FROM receivable_payments WHERE customer_id=:c ORDER BY created_at DESC LIMIT 1",c=str(arid[0][1]))
            g=await q("SELECT count(*) FROM general_ledger_entries WHERE doc_tipo='cobro' AND doc_id=:i",i=str(n[0][0])) if n else [[0]]; ok("asiento del cobro",g[0][0]==2,(g,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
            r=await h.post(f"/api/v1/companies/{CID}/accounts-receivable/payments/{n[0][0]}/void",json=dict(motivo="ensayo")); ok("anula el cobro",r.status_code==200,(r.status_code,r.text))
            g=await q("SELECT count(*) FROM general_ledger_entries WHERE doc_tipo='anulacion_cobro'"); ok("asiento inverso del cobro",g[0][0]==2,g)
        # 6. venta de mostrador y anulacion
        como("vend"); v=dict(company_id=CID,warehouse_id=WH,customer_id=cl[2],condicion="contado",tipo_comprobante="ticket",punto_emision="001",items=[dict(product_id=prods[0],cantidad=1,precio_unitario=5000,iva_tasa=10)],payments=[dict(forma_pago="EFECTIVO",monto=5000)])
        r=await h.post("/api/v1/sales",json=v); ok("venta de mostrador",r.status_code in(200,201),(r.status_code,r.text))
        if r.status_code in(200,201):
            i=r.json()["id"]; r=await h.post(f"/api/v1/sales/{i}/cancel?motivo=x"); ok("vendedor NO anula",r.status_code==403,(r.status_code,r.text))
            como("sup"); r=await h.post(f"/api/v1/sales/{i}/cancel"); ok("sin motivo NO anula",r.status_code==400,(r.status_code,r.text))
            r=await h.post(f"/api/v1/sales/{i}/cancel?motivo=ensayo"); ok("supervisor anula con motivo",r.status_code==200,(r.status_code,r.text))
            g=await q("SELECT sum(CASE WHEN tipo='debe' THEN monto ELSE -monto END),count(*) FROM general_ledger_entries WHERE doc_id=:i",i=i); ok("anulacion revierte el asiento",g[0][1]>=6 and g[0][0]==0,(g,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
        # 7. compra directa de gasto y pago
        como("adm"); sup=str((await q("SELECT id FROM suppliers WHERE company_id=:c AND cuenta_contable IS NOT NULL AND activo LIMIT 1",c=CID))[0][0]); cta=(await q("SELECT codigo_legacy FROM general_ledger_accounts WHERE company_id=:c AND codigo_legacy LIKE '42%' AND length(codigo_legacy)=4 LIMIT 1",c=CID))[0][0]
        TB="12345678"; r=await h.post(f"/api/v1/purchases/suppliers/{sup}/timbrados",json=dict(timbrado=TB,fecha_inicio=H,fecha_fin=str(hoy.replace(year=hoy.year+1)))); ok("alta de timbrado del proveedor",r.status_code in(200,201),(r.status_code,r.text))
        r=await h.post("/api/v1/purchases/direct-invoice",json=dict(company_id=CID,supplier_id=sup,numero_factura="001-001-9999999",timbrado=TB,fecha=H,fecha_documento=H,tipo_comprobante="gasto",total_gravada_10=110000,items=[dict(descripcion="ensayo",cantidad=1,precio_unitario=110000,iva_tasa=10,account_code=cta)])); ok("factura directa de gasto",r.status_code==201,(r.status_code,r.text))
        if r.status_code==201:
            m=await q("SELECT a.codigo_legacy,e.tipo,e.monto FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id=e.account_id WHERE e.doc_id=:i",i=r.json()["id"]); ok("asiento de gasto, no inventario",{x[0] for x in m}>={cta,"1213"} and not {"1212","1211"}&{x[0] for x in m},(m,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
            inv=r.json()["id"]; ba=(await q("SELECT id FROM bank_accounts WHERE company_id=:c AND account_code IS NOT NULL AND activo LIMIT 1",c=CID))[0][0]
            pp=next((p for p in paths if p.startswith("/api/v1/financial") and "{invoice_id}" in p and "pay" in p and "post" in paths[p]),None); print("     pago por",pp)
            if pp:
                r=await h.post(pp.replace("{invoice_id}",inv),json=dict(payment_method="transferencia",monto=110000,moneda="PYG",fecha_pago=H,bank_account_id=str(ba),referencia="ens")); ok("pago a proveedor",r.status_code in(200,201),(r.status_code,r.text))
                g=await q("SELECT count(*) FROM general_ledger_entries WHERE doc_tipo='pago_proveedor'"); ok("asiento del pago",g[0][0]==2,(g,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
            como("adm"); r=await h.post("/api/v1/distribuidora/treasury/bank-deposit",json=dict(company_id=CID,fecha=H,bank_account_id=str(ba),bank_name="x",account_number="1",monto_efectivo=20000,referencia="B1",created_by=U["ger"]["id"])); ok("deposito bancario",r.status_code in(200,201),(r.status_code,r.text))
            g=await q("SELECT count(*) FROM general_ledger_entries WHERE doc_tipo='deposito'"); ok("asiento del deposito",g[0][0]==2,(g,await q("SELECT doc_tipo,motivo FROM accounting_pending")))
        # pantallas nuevas y principales: que respondan
        como("adm"); per0=H[:7]
        for u in ("/api/v1/employee-accounts/balances","/api/v1/commissions/monthly-base","/api/v1/actividades","/api/v1/credit-accounts/approval-tiers","/api/v1/distribuidora/route-sessions/pending-authorizations","/api/v1/distribuidora/treasury/daily-summary","/api/v1/distribuidora/treasury/global-closings","/api/v1/inteliforce/reporte-diario","/api/v1/integrated-finance/accounting/pendientes","/api/v1/integrated-finance/accounting/diary/export"):
            pr=[p for p in paths if (p==u or p.startswith("/api/v1") and p.endswith(u[7:])) and "get" in paths[p]]
            if not pr: print("     sin ruta GET",u); continue
            req={x["name"]:x for x in paths[pr[0]]["get"].get("parameters",[]) if x["in"]=="query"}
            val=lambda n: CID if n=="company_id" else hoy.year if n in("anio","year") else hoy.month if n in("mes","month") else per0 if "period" in n else H
            r=await h.get(pr[0],params={n:val(n) for n,x in req.items() if x.get("required")}); ok("responde "+pr[0][7:],r.status_code==200,(r.status_code,r.text))
        # 8. informe
        m=await q("SELECT count(*),sum(CASE WHEN tipo='debe' THEN monto ELSE 0 END),sum(CASE WHEN tipo='haber' THEN monto ELSE 0 END) FROM general_ledger_entries WHERE origen_legacy='intelimarket'"); ok("libro propio balanceado",m[0][0]>0 and m[0][1]==m[0][2],m); print("     lineas/debe/haber:",[str(x) for x in m[0]])
        per=await q("SELECT id FROM accounting_periods WHERE company_id=:c AND anio=:a AND mes=:m",c=CID,a=hoy.year,m=hoy.month)
        if per:
            r=await h.get("/api/v1/integrated-finance/accounting/trial-balance",params=dict(company_id=CID,period_id=str(per[0][0]))); ok("el balance muestra lo propio",r.status_code==200 and str(int(m[0][1])) in r.text.replace(".00",""),(r.status_code,r.text[:300]))
        else: print("     sin periodo contable cargado para el mes")
        for tp,u in (("vend","/api/v1/employee-accounts"),("vend","/api/v1/paresa/export/venta?fecha="+H)):
            como(tp); r=await h.get(u); ok(f"vendedor no ve {u.split('?')[0][7:]}",r.status_code in(403,404,422,405),(r.status_code,)); print("     ",r.status_code)
        print("pendientes contables:",[tuple(x) for x in await q("SELECT doc_tipo,motivo FROM accounting_pending")])
    print(f"RESULTADO {sum(R)}/{len(R)}")
try: asyncio.run(asyncio.wait_for(main(),80))
except Exception: traceback.print_exc(limit=-4); print(f"PARCIAL {sum(R)}/{len(R)}")
