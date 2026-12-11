"""Explicit admin-only additive setup, never writes source database."""
import getpass, json, os, secrets
from zoneinfo import ZoneInfo
from .db import ROOT,SOURCE,TARGET,USER,connect,check_source,utcnow

def main():
    p=ROOT/'config.local.json'
    if p.exists():raise SystemExit('Existing config; do not rerun setup. Use start.sh.')
    print('Create only',TARGET,'and',USER,'on localhost MariaDB 3307; grant source SELECT on devices and water_level_logs.')
    if input('Type CREATE DEMO V4: ')!='CREATE DEMO V4':raise SystemExit('Cancelled')
    name=input('DB admin username [root]: ').strip() or 'root';socket=input('Admin Unix socket path (blank=TCP 3307): ').strip() or None
    password=getpass.getpass('Admin DB password (blank only for socket-auth): ')
    mz=input('Measured timezone [Asia/Seoul]: ').strip() or 'Asia/Seoul'; rz=input('Received timezone [Asia/Seoul; use UTC if server stores UTC]: ').strip() or 'Asia/Seoul';ZoneInfo(mz);ZoneInfo(rz)
    secret=secrets.token_urlsafe(32);db=connect(name,password,socket=socket)
    try:
        with db.cursor() as cur:
            check_source(cur)
            cur.execute('SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=%s',(TARGET,))
            if cur.fetchone():raise RuntimeError('Demo DB exists: refuse overwrite or partial rerun')
            cur.execute('SELECT User FROM mysql.user WHERE User=%s',(USER,))
            if cur.fetchone():raise RuntimeError('Demo account exists: refuse overwrite')
            cur.execute(f'SELECT COALESCE(MAX(id),0) AS m FROM {SOURCE}.water_level_logs');base=cur.fetchone()['m']
            # Save credential before DDL, in case of partial failure; explicit recovery required.
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as f:
                if os.geteuid()==0 and os.getenv('SUDO_UID'):os.fchown(f.fileno(),int(os.environ['SUDO_UID']),int(os.environ['SUDO_GID']))
                json.dump(dict(password=secret,measured_timezone=mz,received_timezone=rz),f)
            cur.execute(f'CREATE DATABASE {TARGET} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci');cur.execute(f'USE {TARGET}')
            for stmt in (ROOT/'live/schema.sql').read_text().split(';'):
                if stmt.strip():cur.execute(stmt)
            cur.execute('INSERT INTO demo_meta VALUES (1,%s,%s,%s,%s)',('4.0',base,base,utcnow()))
            cur.execute(f"CREATE USER '{USER}'@'127.0.0.1' IDENTIFIED BY %s",(secret,))
            for table in ('devices','water_level_logs'):cur.execute(f"GRANT SELECT ON {SOURCE}.{table} TO '{USER}'@'127.0.0.1'")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE ON {TARGET}.* TO '{USER}'@'127.0.0.1'")
        db.commit()
    finally:db.close()
    with connect(USER,secret) as test:
        with test.cursor() as cur:
            check_source(cur);cur.execute(f'SELECT * FROM {TARGET}.demo_meta');print('SETUP PASS',cur.fetchone());cur.execute('SHOW GRANTS');print(cur.fetchall())
if __name__=='__main__':main()
