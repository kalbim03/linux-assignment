"""Local HTTP display + read-only JSON endpoints. Existing web backend may proxy them."""
import json,logging,threading,time
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from .db import ROOT,TARGET,USER,config,connect,step
from .forest import Forest
from .analysis import DEVICES,timestamp
log=logging.getLogger('dbai-v4')

def query(cfg,path,params):
    with connect(USER,cfg['password']) as db:
        with db.cursor() as cur:
            if path=='/api/latest':
                rows=[]
                for d in DEVICES:
                    cur.execute(f'SELECT * FROM {TARGET}.demo_measurements WHERE device_id=%s ORDER BY source_id DESC LIMIT 1',(d,));r=cur.fetchone()
                    if not r:rows.append({'device_id':d,'freshness':'NO_DATA'});continue
                    r['result']=json.loads(r.pop('result_json'));age=time.time()-timestamp(r['measured_at'],cfg['measured_timezone']);r['freshness']='FRESH' if -5<=age<=15 and r['quality']=='VALID' else 'NOT_CURRENT';r['age_seconds']=round(age,2);rows.append(r)
                return rows
            if path=='/api/health':
                cur.execute(f'SELECT * FROM {TARGET}.demo_meta WHERE id=1');return cur.fetchone()
            d=params.get('device_id',[''])[0]
            if d not in DEVICES:raise ValueError('device_id required')
            n=int(params.get('limit',['100'])[0]);
            if not 1<=n<=500:raise ValueError('limit must be 1..500')
            table,order=('demo_measurements','source_id') if path=='/api/history' else ('demo_alerts','id')
            cur.execute(f'SELECT * FROM {TARGET}.{table} WHERE device_id=%s ORDER BY {order} DESC LIMIT %s',(d,n));rows=cur.fetchall()
            for r in rows:
                if 'result_json' in r:r['result']=json.loads(r.pop('result_json'))
            return rows

def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s');cfg=config();model=Forest(ROOT/'model/forest.json'); stop=threading.Event(); failed=threading.Event();failed.set()
    def poll():
        while not stop.is_set():
            try:
                with connect(USER,cfg['password']) as db:
                    n=step(db,cfg,model)
                if n:log.info('processed source records: %s',n)
                failed.clear();stop.wait(0.5 if n>=100 else 1)
            except Exception:
                failed.set();log.exception('Poll failed; transaction rolled back. Existing source untouched. Retrying in 5s.');stop.wait(5)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            u=urlsplit(self.path)
            if u.path=='/':return self.send(200,(ROOT/'dashboard.html').read_bytes(),'text/html; charset=utf-8')
            if u.path not in ('/api/latest','/api/history','/api/alerts','/api/health'):return self.send(404,b'{"error":"not found"}')
            try:
                result=query(cfg,u.path,parse_qs(u.query));payload={'mode':'LIVE_DEMO','model_source':'SIMULATED','input_source':'TEAM_DB_UNVERIFIED','worker_ok':not failed.is_set(),'data':result}
                self.send(200,json.dumps(payload,default=str,ensure_ascii=False,allow_nan=False).encode())
            except ValueError as e:self.send(400,json.dumps({'error':str(e)}).encode())
            except Exception:log.exception('API query failed');self.send(503,b'{"error":"DB unavailable"}')
        def send(self,status,body,ctype='application/json; charset=utf-8'):
            self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    # Bind before starting worker; no external listener by default.
    http=ThreadingHTTPServer(('127.0.0.1',8088),Handler);thread=threading.Thread(target=poll,daemon=True);thread.start();log.info('LIVE DEMO: http://127.0.0.1:8088 ; model SIMULATED; existing MQTT collector remains running')
    try:http.serve_forever(poll_interval=.5)
    except KeyboardInterrupt:pass
    finally:stop.set();http.server_close();thread.join(timeout=15)
if __name__=='__main__':main()
