"""Planilla de precios (07-19) por la API, sobre la copia levantada con levantar.sh.   python3 planilla_precios.py"""
import json, urllib.error, urllib.request
B = "http://127.0.0.1:8099/api"
def pedir(m, u, d=None, t=None):
    r = urllib.request.Request(B + u, method=m, data=json.dumps(d).encode() if d is not None else None, headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {t}"} if t else {})})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return x.status, json.loads(x.read() or "null")
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or "null")
T = pedir("GET", "/ensayo/entrar?rol=admin")[1]["access_token"]; P = "/v1/distribuidora/planilla-precios"; mal = 0
def ver(q, ok, d=""):
    global mal; mal += not ok; print("OK   " if ok else "DIFER", q, d)
def fila(): return next(x for x in pedir("GET", P + "?q=1445", t=T)[1]["productos"] if x["sku"] == "1445")
a = fila(); ver("trae los 8 precios", len(a["precios"]) == 8, a)
s, r = pedir("POST", P, {"cambios": [{"product_id": a["id"], "precios": {"pl1": 100}}]}, T); ver("bajo costo avisa y no guarda", s == 409 and fila() == a, r)
v = a["precios"]["pl1"] + 100
s, r = pedir("POST", P, {"cambios": [{"product_id": a["id"], "precios": {"pl1": v, "pl3": v - 20}, "minimos": {"pl3": 48}}], "motivo": "ensayo"}, T); z = fila()
ver("guarda precio y tramo", s == 200 and r["cambiados"] == 2 and z["precios"]["pl1"] == v and z["minimos"]["pl3"] == 48, r)
h = pedir("GET", f"{P}/{a['id']}/historial", t=T)[1]; ver("queda en el historial", len(h) >= 2 and h[0]["motivo"] == "ensayo", h[:1])
s, r = pedir("POST", P + "/porcentaje", {"niveles": ["pl1"], "porcentaje": 3}, T); ver("sin filtro no cambia todo", s == 400, r)
s, r = pedir("POST", P + "/porcentaje", {"niveles": ["pl1", "pl4"], "porcentaje": 3, "q": "1445"}, T)
ver("porcentaje previsualiza hacia arriba", s == 200 and r[0]["precios"]["pl1"] == -(-v * 103 // 100) and fila() == z, r)
for f in ("bajo_costo", "sin_costo", "sin_precio", "costo_subio"): s, r = pedir("GET", f"{P}?solo={f}&limit=5", t=T); ver("filtro " + f, s == 200, r["total"] if s == 200 else r)
print(f"{mal} MAL" if mal else "TODO BIEN")
