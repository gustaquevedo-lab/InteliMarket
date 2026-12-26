import ast,re,sys,asyncio,asyncpg,pathlib,collections
async def main():
    c=await asyncpg.connect("postgresql://intelimarket@127.0.0.1:5455/base_ensayo2"); n=0; bad=collections.OrderedDict()
    for f in sorted(pathlib.Path("api/src").rglob("*.py")):
        try: tr=ast.parse(f.read_text())
        except Exception as e: print("AST",f,e); continue
        for x in ast.walk(tr):
            if isinstance(x,ast.Call) and getattr(x.func,"id",getattr(x.func,"attr",""))in("text","_filas","_fila","sa_text"):
                for a in x.args[:2]:
                    if isinstance(a,ast.Constant) and isinstance(a.value,str) and re.match(r"\s*(select|insert|update|delete|with)\b",a.value,re.I):
                        ps=[]
                        def r(m):
                            if m.group(1) not in ps: ps.append(m.group(1))
                            return "$%d"%(ps.index(m.group(1))+1)
                        s=re.sub(r"(?<![:\w\\]):(\w+)",r,a.value).replace("\\:",":"); n+=1
                        try: await c.prepare(s)
                        except Exception as e: bad.setdefault(str(f),[]).append((a.lineno,type(e).__name__,str(e).split("\n")[0][:110]))
    print(n,"consultas;",sum(map(len,bad.values())),"invalidas")
    for f,l in bad.items():
        for i in l: print(f"{f}:{i[0]}|{i[1]}|{i[2]}")
asyncio.run(main())
