"""Read-only connection and live sample check with teammate's existing account."""
import getpass,json,time
from .db import connect,check_source,SOURCE,COLS
from .analysis import DEVICES,timestamp
from zoneinfo import ZoneInfo

def main():
    mz=input('Measured timezone [Asia/Seoul]: ').strip() or 'Asia/Seoul'; rz=input('Received timezone [Asia/Seoul]: ').strip() or 'Asia/Seoul';ZoneInfo(mz);ZoneInfo(rz)
    password=getpass.getpass('Existing dss_user password (not recorded): ')
    with connect('dss_user',password) as db:
        with db.cursor() as cur:
            check_source(cur)
            cur.execute('SELECT @@hostname AS host,@@port AS port,VERSION() AS version,@@global.time_zone AS global_tz,@@system_time_zone AS system_tz,UTC_TIMESTAMP() AS utc');print(json.dumps(cur.fetchone(),default=str))
            for device in DEVICES:
                cur.execute(f'SELECT {COLS} FROM {SOURCE}.water_level_logs WHERE device_id=%s ORDER BY id DESC LIMIT 1',(device,));r=cur.fetchone()
                if not r:print(device,'NO_DATA');continue
                print(json.dumps(r,default=str));now=time.time();t=timestamp(r['measured_at'],mz);rc=timestamp(r['received_at'],rz);print('age_s=',round(now-t,2),'receive_age_s=',round(now-rc,2),'clock/order reasonable=',-5<=now-t<=15 and -5<=now-rc<=15 and rc>=t-5)
                print('physical_range_ok=',r['distance_cm'] is not None and 2<=float(r['distance_cm'])<=30 and r['sensor_status']=='ok')
    print('READ ONLY: source schema/registry checked; no data written. Inspect new sample IDs and clocks before setup.')
if __name__=='__main__':main()
