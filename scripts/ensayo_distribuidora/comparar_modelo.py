"""Compara cada tabla, columna y largo de texto del modelo con la base de la COPIA. Sin salida = igual.
  desde ~/intelimarket (o la carpeta del codigo a probar), con su .env cargado:  python comparar_modelo.py [base]"""
import glob,importlib,sys,subprocess,re,ast
sys.path.insert(0,'.')
from sqlalchemy import String
for f in glob.glob('api/src/**/models.py',recursive=True):
    try: importlib.import_module(f[:-3].replace('/','.'))
    except Exception as e: print('no importa',f,repr(e)[:100])
from api.src.db import Base
o=subprocess.run(['psql','-h','127.0.0.1','-p','5455','-U','intelimarket',(sys.argv+['pantallas'])[1],'-AtF','|','-c',"select table_name,column_name,data_type,coalesce(character_maximum_length,0),is_nullable from information_schema.columns where table_schema='public'"],capture_output=True,text=True).stdout
db={(a,b):(c,int(d)) for a,b,c,d,_ in (l.split('|') for l in o.splitlines())}; tablas={k[0] for k in db}
print('tablas del modelo que no existen:',sorted(t for t in Base.metadata.tables if t.split('.')[-1] not in tablas))
for t in Base.metadata.tables.values():
    if t.name not in tablas: continue
    for c in t.columns:
        x=db.get((t.name,c.name))
        if not x: print('FALTA COLUMNA',t.name,c.name); continue
        n=getattr(c.type,'length',None)
        if x[0]=='character varying' and x[1] and (n is None or n>x[1]) and not hasattr(c.type,'enums'): print('MAS CORTA',t.name,c.name,'modelo',n,'base',x[1])
