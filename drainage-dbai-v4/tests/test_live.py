import unittest, tempfile, sqlite3, json, re, time, hashlib
from pathlib import Path
from datetime import datetime,timezone
from live.analysis import process,DEVICES
from live.db import ROOT,step
from live.forest import Forest
from live.core import NAMES,extract_run
MODEL=Forest(ROOT/'model/forest.json')
T=1796940000
class Normal:
    sha='test-only';threshold=-.5
    def score(self,v):return -.4

def row(t,level=3,device=DEVICES[0],sid=1,status='ok',received=None):
    return dict(id=sid,device_id=device,seq_no=sid,measured_at=datetime.fromtimestamp(t,timezone.utc).replace(tzinfo=None).isoformat(' '),received_at=datetime.fromtimestamp(received if received is not None else t,timezone.utc).replace(tzinfo=None).isoformat(' '),distance_cm=30-level,sensor_status=status)

def calc(r,s=None,model=MODEL,now=None):return process(r,s,model,T if now is None else now,'UTC','UTC')
class TestAnalysis(unittest.TestCase):
    def test_first_high(self):
        r,s=calc(row(T,20));self.assertEqual((r['A'],r['B'],r['C'],r['fusion']),('ANOMALY','NOT_READY','NOT_READY','ANOMALY'));self.assertEqual(r['transitions'],[['HIGH_LEVEL','OPEN']]);self.assertEqual(r['model_source'],'SIMULATED')
    def test_physical_outside(self):
        r,_=calc(row(T,-164));self.assertEqual(r['quality'],'INVALID');self.assertIsNone(r['level'])
    def test_timeout(self):
        _,s=calc(row(T,20));r,s=calc(row(T+5,status='timeout'),s,now=T+5);self.assertEqual(r['fusion'],'SENSOR_ERROR');self.assertEqual(s['active'],['HIGH_LEVEL']);self.assertFalse(r['transitions'])
    def test_clock(self):
        r,_=calc(row(T,received=T-100));self.assertEqual(r['quality'],'STALE');self.assertEqual(r['reason'],'CLOCK_OR_STALE')
    def test_stale(self):self.assertEqual(calc(row(T-16))[0]['quality'],'STALE')
    def test_future(self):self.assertEqual(calc(row(T+6))[0]['quality'],'STALE')
    def test_order(self):
        _,s=calc(row(T));r,s=calc(row(T),s);self.assertEqual(r['quality'],'OUT_OF_ORDER');self.assertEqual(len(s['window']),1)
    def test_gap(self):
        s=None
        for i in range(13):r,s=calc(row(T+5*i),s,now=T+5*i)
        self.assertIsNotNone(r['features']);r,s=calc(row(T+71),s,now=T+71);self.assertIsNone(r['features'])
    def test_features_match_core(self):
        s=None;samples=[];outputs=[]
        for i in range(24):
            t=T+5*i;v=3+(i%5)*.1 if i<15 else 16+(i%2)*.3
            r,s=calc(row(t,v,sid=i),s,now=t);outputs.append(r['features']);samples.append(dict(measured_at=datetime.fromtimestamp(t,timezone.utc).isoformat(),water_level_cm=v,message_id=str(i),quality='VALID',calibration_id=1,continuity_key='x',wire_utf8=json.dumps({'device_id':DEVICES[0]})))
        for o,f in zip(outputs,extract_run({'run_id':'1','samples':samples},{'split':'LIVE'},{'calibration_version':'1'},15,device_id=DEVICES[0],sensor_id='s')):
            if f['status']!='READY':self.assertIsNone(o)
            else:
                for k in NAMES:self.assertAlmostEqual(o[k],f['features'][k],places=10)
    def test_recovery(self):
        _,s=calc(row(T,20),model=Normal())
        for i in range(1,25):r,s=calc(row(T+5*i,3),s,model=Normal(),now=T+5*i)
        self.assertEqual(s['active'],[])
    def test_no_repeat_open(self):
        _,s=calc(row(T,20));r,s=calc(row(T+5,20),s,now=T+5);self.assertFalse(r['transitions'])
    def test_portable_model_checksum(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'x.json';p.write_text('{}');p.with_suffix('.sha256').write_text('bad');self.assertRaises(ValueError,Forest,p)
    def test_report(self):
        report=json.loads((ROOT/'model/report.json').read_text());self.assertEqual(report['model_sha256'],MODEL.sha);self.assertLess(report['portable_score_max_abs_error'],1e-12);self.assertEqual(report['metrics']['C']['fp'],4)
class Cursor:
    def __init__(self,db):self.db=db;self.c=db.con.cursor()
    def __enter__(self):return self
    def __exit__(self,*a):self.c.close()
    def execute(self,sql,args=()):
        self.db.sql.append(sql)
        if self.db.fail and 'INSERT INTO drainage_dbai_demo_v4.demo_alerts' in sql:raise RuntimeError('injected')
        sql=sql.replace('%s','?').replace(' FOR UPDATE','')
        sql=sql.replace('ON DUPLICATE KEY UPDATE state_json=VALUES(state_json)','ON CONFLICT(device_id) DO UPDATE SET state_json=excluded.state_json')
        self.c.execute(sql,args)
    def fetchone(self):
        r=self.c.fetchone();return dict(r) if r is not None else None
    def fetchall(self):return [dict(r) for r in self.c.fetchall()]
class FakeDB:
    def __init__(self):
        self.con=sqlite3.connect(':memory:');self.con.row_factory=sqlite3.Row;self.sql=[];self.fail=False
        self.con.executescript('''ATTACH DATABASE ':memory:' AS samcheok_dss;ATTACH DATABASE ':memory:' AS drainage_dbai_demo_v4;
CREATE TABLE samcheok_dss.devices(device_id TEXT,sensor_height_cm REAL,warning_depth_cm REAL,critical_depth_cm REAL);
CREATE TABLE samcheok_dss.water_level_logs(id INTEGER PRIMARY KEY,device_id TEXT,seq_no INTEGER,measured_at TEXT,received_at TEXT,distance_cm REAL,sensor_status TEXT);
CREATE TABLE drainage_dbai_demo_v4.demo_meta(id INTEGER PRIMARY KEY,source_cursor INTEGER,source_baseline INTEGER);
INSERT INTO drainage_dbai_demo_v4.demo_meta VALUES(1,1,1);
CREATE TABLE drainage_dbai_demo_v4.device_state(device_id TEXT PRIMARY KEY,state_json TEXT);
CREATE TABLE drainage_dbai_demo_v4.demo_measurements(source_id INTEGER PRIMARY KEY,device_id TEXT,seq_no INTEGER,measured_at TEXT,received_at TEXT,analyzed_at TEXT,distance_cm REAL,water_level_cm REAL,quality TEXT,model_a TEXT,model_b TEXT,model_c TEXT,fusion TEXT,severity TEXT,result_json TEXT);
CREATE TABLE drainage_dbai_demo_v4.demo_alerts(source_id INTEGER,device_id TEXT,alert_type TEXT,transition TEXT,created_at TEXT);
''');self.con.executemany('INSERT INTO samcheok_dss.devices VALUES(?,?,?,?)',[(d,30,15,22) for d in DEVICES]);self.add(row(T,sid=1));self.con.commit()
    def add(self,r):self.con.execute('INSERT INTO samcheok_dss.water_level_logs VALUES(?,?,?,?,?,?,?)',tuple(r[k] for k in ('id','device_id','seq_no','measured_at','received_at','distance_cm','sensor_status')));self.con.commit()
    def cursor(self):return Cursor(self)
    def commit(self):self.con.commit()
    def rollback(self):self.con.rollback()
    def run(self):return step(self,{'measured_timezone':'UTC','received_timezone':'UTC'},MODEL,lambda:T)
class TestDB(unittest.TestCase):
    def test_two_devices_and_no_replay(self):
        db=FakeDB();db.add(row(T,20,sid=2));db.add(row(T,3,device=DEVICES[1],sid=3));self.assertEqual(db.run(),2);self.assertEqual(db.run(),0);self.assertEqual(db.con.execute('SELECT COUNT(*) FROM drainage_dbai_demo_v4.demo_measurements').fetchone()[0],2);self.assertEqual(db.con.execute('SELECT COUNT(*) FROM drainage_dbai_demo_v4.demo_alerts').fetchone()[0],1);self.assertTrue(all(not re.match(r'\s*(INSERT|UPDATE|DELETE|DROP|ALTER).*samcheok_dss',q,re.I) for q in db.sql))
    def test_rollback_retry(self):
        db=FakeDB();db.add(row(T,20,sid=2));db.fail=True;self.assertRaises(RuntimeError,db.run);self.assertEqual(db.con.execute('SELECT COUNT(*) FROM drainage_dbai_demo_v4.demo_measurements').fetchone()[0],0);db.fail=False;self.assertEqual(db.run(),1)
    def test_late_commit(self):
        db=FakeDB();db.add(row(T,20,sid=3));db.run();db.add(row(T,3,device=DEVICES[1],sid=2));self.assertEqual(db.run(),1);self.assertEqual(db.con.execute('SELECT source_cursor FROM drainage_dbai_demo_v4.demo_meta').fetchone()[0],3)
    def test_reset_detection(self):
        db=FakeDB();db.add(row(T,sid=3));db.run();db.con.execute('DELETE FROM samcheok_dss.water_level_logs WHERE id>1');db.con.commit();self.assertRaises(RuntimeError,db.run)
if __name__=='__main__':unittest.main()
