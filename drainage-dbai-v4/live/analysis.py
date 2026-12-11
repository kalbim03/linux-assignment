"""Live demo analysis. Input provenance and synthetic training are separate."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from statistics import fmean,pstdev
import math
from .core import NAMES,evaluate,unavailable,history_features,fusion
DEVICES=('esp32-drain-01','esp32-drain-02')
RULES={'RAPID_RISE':(('rate_cm_per_sec',.6),('delta_level_cm',3.0)), 'SUSTAINED_HIGH':(('water_level_cm',15.0),('high_level_duration_s',10.0)), 'DRAINAGE_DELAY':(('stable_elevated_seconds',20.0),('mean_30s',10.0)), 'IRREGULAR_PATTERN':(('std_60s',3.0),('large_reversals_30s',2))}

def timestamp(value,zone):
    t=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
    if t.tzinfo is None:t=t.replace(tzinfo=ZoneInfo(zone))
    return t.astimezone(timezone.utc).timestamp()

def number(x):
    if x is None or isinstance(x,bool): raise ValueError('missing number')
    v=float(x)
    if not math.isfinite(v):raise ValueError('nonfinite')
    return v

def process(row,state,model,now,measured_tz='Asia/Seoul',received_tz='Asia/Seoul',height=30.0):
    # No source timestamp substitution; invalid measurements cannot mutate active alerts.
    state=dict(state or {}); state['window']=[list(p) for p in state.get('window',[])]
    state['active']=list(state.get('active',[])); state.setdefault('pending',{});state['pending']=dict(state['pending'])
    result={'quality':'VALID','level':None,'features':None,'A':'NOT_READY','B':'NOT_READY','C':'NOT_READY','fusion':'NOT_READY','types':[],'score':None,'active':state['active'][:],'transitions':[],'reason':None,'model_source':'SIMULATED','input_source':'TEAM_DB_UNVERIFIED','model_sha256':model.sha}
    def exclude(quality,reason,reset=True):
        result.update(quality=quality,reason=reason,fusion='SENSOR_ERROR' if quality=='SENSOR_ERROR' else 'NOT_READY')
        if reset:state.update(window=[],start=None,high_start=None,pending={},normal_count=0,normal_start=None)
        return result,state
    try: t=timestamp(row['measured_at'],measured_tz); r=timestamp(row['received_at'],received_tz)
    except (ValueError,TypeError,KeyError,OverflowError):return exclude('INVALID','TIMESTAMP_FORMAT')
    if t>now+5 or r>now+5 or r<t-5 or now-t>15 or now-r>15: return exclude('STALE','CLOCK_OR_STALE')
    if state.get('last') is not None and t<=state['last']:return exclude('OUT_OF_ORDER','NON_INCREASING_TIME',False)
    if state.get('last') is None or t-state['last']>10:state.update(window=[],start=None,high_start=None,pending={},normal_count=0,normal_start=None)
    state['last']=t
    if str(row['sensor_status']).lower()!='ok':return exclude('SENSOR_ERROR','SENSOR_'+str(row['sensor_status']))
    try: distance=number(row['distance_cm']); level=height-distance
    except (ValueError,TypeError):return exclude('INVALID','DISTANCE_MISSING')
    if not 2<=distance<=height:return exclude('INVALID','PHYSICAL_RANGE')
    result['level']=level
    if state.get('start') is None:state['start']=t
    if level>=15:
        if state.get('high_start') is None:state['high_start']=t
    else:state['high_start']=None
    w=[p for p in state['window'] if t-p[0]<=60]; w.append([t,level]); state['window']=w
    # Same 30s/60s readiness criteria and nine features as v3.1.
    recent=[p for p in w if t-p[0]<=30]
    a=evaluate({'HIGH_WATER_LEVEL':(('water_level_cm',15.0),)},{'water_level_cm':level})
    b=c=unavailable('INSUFFICIENT_WINDOW')
    if t-state['start']>=60 and len(w)>=11 and len(recent)>=6 and t-w[0][0]>=55 and t-recent[0][0]>=25:
        times=[p[0]-w[0][0] for p in w]; levels=[p[1] for p in w]; mt,ml=fmean(times),fmean(levels)
        trend=sum((x-mt)*(y-ml) for x,y in zip(times,levels))/sum((x-mt)**2 for x in times)
        delta=level-levels[-2]; values=dict(zip(NAMES,(level,delta,delta/(times[-1]-times[-2]),fmean(p[1] for p in recent),ml,pstdev(levels),max(levels),trend,t-state['high_start'] if state['high_start'] is not None else 0.0)))
        # The plateau rule only needs >=20 seconds, so the 60-second history suffices.
        hs=history_features([(datetime.fromtimestamp(p[0],timezone.utc),p[1]) for p in w],10.,1.,3.)
        b=evaluate(RULES,{**values,**hs}); score=model.score(values); c={'status':'ANOMALY' if score<model.threshold else 'NORMAL','executed':True};result.update(features=values,score=score)
    combined,kinds=fusion({'A':a,'B':b,'C':c});result.update(A=a['status'],B=b['status'],C=c['status'],fusion=combined,types=kinds)
    # Demo policy: immediate high; other types need 3 consecutive/10s; clear after 7/30s normal.
    active=set(state['active']); pending={}
    for kind in kinds:
        prev=state['pending'].get(kind,[0,t]); count=prev[0]+1; pending[kind]=[count,prev[1]]
        if kind not in active and (kind=='HIGH_LEVEL' or (count>=3 and t-prev[1]>=10)):
            active.add(kind);result['transitions'].append([kind,'OPEN'])
    state['pending']=pending
    if combined=='NORMAL':
        if not state.get('normal_count'):state['normal_start']=t
        state['normal_count']=state.get('normal_count',0)+1
        if state['normal_count']>=7 and t-state['normal_start']>=30:
            for k in sorted(active):result['transitions'].append([k,'RESOLVE'])
            active.clear()
    else:state.update(normal_count=0,normal_start=None)
    state['active']=sorted(active);result['active']=state['active'][:]
    return result,state
