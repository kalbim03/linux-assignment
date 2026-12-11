import json, os, re, time
from pathlib import Path
from datetime import datetime,timezone
from .analysis import DEVICES,process
ROOT=Path(__file__).resolve().parents[1]
SOURCE='samcheok_dss'; TARGET='drainage_dbai_demo_v4'; USER='drainage_demo_v4'
COLS='id,device_id,seq_no,measured_at,received_at,distance_cm,sensor_status'
def config():
    p=ROOT/'config.local.json'
    if not p.exists():raise RuntimeError('Run setup-db.sh first')
    if p.stat().st_mode&0o077:raise RuntimeError('config.local.json permissions must be 0600')
    c=json.loads(p.read_text());return c

def connect(user,password,*,socket=None):
    import pymysql
    opts=dict(user=user,password=password,charset='utf8mb4',connect_timeout=5,read_timeout=10,write_timeout=10,autocommit=False,cursorclass=pymysql.cursors.DictCursor)
    if socket:opts['unix_socket']=socket
    else:opts.update(host='127.0.0.1',port=3307)
    db=pymysql.connect(**opts)
    try:
        with db.cursor() as cur:
            cur.execute('SELECT @@port AS port, @@hostname AS host, VERSION() AS version'); info=cur.fetchone()
            if info['port']!=3307 or 'MariaDB' not in info['version']:raise RuntimeError('Wrong DB server; expected MariaDB port 3307')
            cur.execute("SET SESSION time_zone='+00:00'")
        return db
    except BaseException:db.close();raise

def check_source(cur):
    cur.execute(f'SELECT {COLS} FROM {SOURCE}.water_level_logs LIMIT 0')
    cur.execute(f'SELECT device_id,sensor_height_cm,warning_depth_cm,critical_depth_cm FROM {SOURCE}.devices WHERE device_id IN (%s,%s)',DEVICES)
    rows=cur.fetchall()
    if {r['device_id'] for r in rows}!=set(DEVICES) or any(tuple(float(r[k]) for k in ('sensor_height_cm','warning_depth_cm','critical_depth_cm'))!=(30.,15.,22.) for r in rows):raise RuntimeError('Device or height/threshold differs from exports; review before run')

def utcnow():return datetime.now(timezone.utc).replace(tzinfo=None)

def step(db,cfg,model,clock=time.time):
    try:
        with db.cursor() as cur:
            cur.execute(f'SELECT source_cursor,source_baseline FROM {TARGET}.demo_meta WHERE id=1 FOR UPDATE'); meta=cur.fetchone()
            if not meta:raise RuntimeError('No demo metadata')
            cursor=meta['source_cursor'];cur.execute(f'SELECT MAX(id) AS m FROM {SOURCE}.water_level_logs'); maximum=cur.fetchone()['m']
            if (maximum is None and cursor>0) or (maximum is not None and maximum<cursor):raise RuntimeError('Source reset detected; stop, do not reset cursor')
            check_source(cur)
            cur.execute(f'SELECT {COLS} FROM {SOURCE}.water_level_logs w WHERE id>%s AND device_id IN (%s,%s) AND NOT EXISTS (SELECT 1 FROM {TARGET}.demo_measurements d WHERE d.source_id=w.id) ORDER BY id LIMIT 100',(meta['source_baseline'],*DEVICES));rows=cur.fetchall()
            for row in rows:
                source_id=row['id']; cursor=max(cursor,source_id); device=row['device_id']
                if device not in DEVICES:continue
                cur.execute(f'SELECT state_json FROM {TARGET}.device_state WHERE device_id=%s',(device,)); saved=cur.fetchone(); state=json.loads(saved['state_json']) if saved else {}
                result,state=process(row,state,model,clock(),cfg['measured_timezone'],cfg['received_timezone'])
                severity='CRITICAL' if result['level'] is not None and result['level']>=22 else 'WARNING' if result['active'] else 'INFO'
                cur.execute(f'''INSERT INTO {TARGET}.demo_measurements (source_id,device_id,seq_no,measured_at,received_at,analyzed_at,distance_cm,water_level_cm,quality,model_a,model_b,model_c,fusion,severity,result_json) VALUES ({','.join(['%s']*15)})''',(source_id,device,row['seq_no'],row['measured_at'],row['received_at'],utcnow(),row['distance_cm'],result['level'],result['quality'],result['A'],result['B'],result['C'],result['fusion'],severity,json.dumps(result,allow_nan=False)))
                for kind,transition in result['transitions']:
                    cur.execute(f'INSERT INTO {TARGET}.demo_alerts(source_id,device_id,alert_type,transition,created_at) VALUES (%s,%s,%s,%s,%s)',(source_id,device,kind,transition,utcnow()))
                cur.execute(f'INSERT INTO {TARGET}.device_state(device_id,state_json) VALUES (%s,%s) ON DUPLICATE KEY UPDATE state_json=VALUES(state_json)',(device,json.dumps(state,allow_nan=False)))
            cur.execute(f'UPDATE {TARGET}.demo_meta SET source_cursor=%s WHERE id=1',(cursor,))
        db.commit();return len(rows)
    except BaseException:db.rollback();raise
