"""Tiempo en el servidor de cada consulta que hizo el recorrido.   python3 tiempos.py < resumen.json   (corre en el servidor, sin tunel)"""
import concurrent.futures as cf, gzip, json, sys, time, urllib.request
B = "http://127.0.0.1:8099"
rol = sys.argv[1] if len(sys.argv) > 1 else "admin"
tok = json.load(urllib.request.urlopen(f"{B}/api/ensayo/entrar?rol={rol}"))["access_token"]
de = {}
for e in json.load(sys.stdin):
    for u in e.get("pide", []):
        m, r = u.split(" ", 1)
        if m == "GET": de.setdefault(r, []).append(e["p"])
def uno(u):
    t = time.time()
    try:
        r = urllib.request.urlopen(urllib.request.Request(B + u, headers={"Authorization": "Bearer " + tok, "Accept-Encoding": "gzip"}), timeout=40); n = len(r.read()); c = r.status
    except urllib.error.HTTPError as x: n, c = 0, x.code
    except Exception as x: n, c = 0, type(x).__name__
    return time.time() - t, n, c, u
with cf.ThreadPoolExecutor(2) as ex: R = sorted(ex.map(uno, de), reverse=True)
print(len(R), "consultas;", sum(r[0] > 1 for r in R), "de mas de 1 s;", sum(r[1] > 300000 for r in R), "de mas de 300 KB")
for t, n, c, u in R:
    if t > 0.7 or n > 300000: print(f"{t:6.2f}s {n // 1024:6d}KB {c} {u[:130]}  <- {' '.join(sorted(set(de[u]))[:4])}")
