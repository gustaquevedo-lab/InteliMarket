import sys,re,types,importlib.util
from sqlalchemy import create_engine
import alembic.op as op
url=sys.argv[1]; vs=sys.argv[2:]
from alembic.migration import MigrationContext
from alembic.operations import Operations
e=create_engine(url)
with e.begin() as c:
    ctx=MigrationContext.configure(c)
    with Operations.context(ctx):
        for v in vs:
            sp=importlib.util.spec_from_file_location("m",v); m=importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
            m.upgrade()
            n=c.exec_driver_sql("UPDATE alembic_version SET version_num=%s WHERE version_num=%s",(m.revision,m.down_revision)).rowcount
            assert n==1,(m.revision,n); print("ok",m.revision)
