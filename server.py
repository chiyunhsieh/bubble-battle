import os, json, time, math, random, secrets, sqlite3, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
ROOT=Path(__file__).parent
DB=os.getenv('DB_PATH',str(ROOT/'battle.db'))
rooms={}; lock=threading.RLock(); W,H=720,420
colors=['#45c9f5','#f18b9e','#b7a0fa','#ffbf68']
def db():
 c=sqlite3.connect(DB); c.execute('create table if not exists rooms(code primary key, data text)'); c.execute('create table if not exists history(code, data text)'); return c
def save(r):
 with db() as c:c.execute('insert or replace into rooms values (?,?)',(r['code'],json.dumps({k:r[k] for k in ['code','host','bank','mode','duration','weight','shrink']})))
with db() as c:
 for code,data in c.execute('select * from rooms'):rooms[code]=dict(json.loads(data),phase='lobby',players={},dots=[],left=0,boss=0,zone=0)
def spawn():return [random.uniform(25,W-25),random.uniform(25,H-25)]
def parse(s):
 rows=[[x.strip() for x in l.replace('，',',').split(',')] for l in s.splitlines() if l.strip()]; pairs=[x for x in rows if len(x)==2 and all(x)]; out=[dict(text=x[0],answer=x[1],opts=x[1:]) for x in rows if len(x)==5 and all(x) and len(set(x[1:]))==4]
 for p in pairs:
  for k in [0,1]:
   if len({x[1-k] for x in pairs if x[k]==p[k]})!=1:continue
   d=list({x[1-k] for x in pairs if x[1-k]!=p[1-k]})
   if len(d)>=3:out.append(dict(text=p[k],answer=p[1-k],opts=[p[1-k]]+random.sample(d,3)))
 return out
def ask(r,p):
 if not p['deck']:p['deck']=random.sample(range(len(r['qs'])),len(r['qs']))
 q=r['qs'][p['deck'].pop()];p['q']=dict(q,opts=random.sample(q['opts'],4),id=secrets.token_hex(8))
def reset(p):
 p.update(xy=spawn(),study=0,play=0,correct=0,attempts=0,combo=0,charges=0,shield=0,waves=0,splits=0,split=0,boost=0,dead=0,safe=3,mass=0,dx=0,dy=0,seen=time.monotonic(),wrong=[],deck=[],q=None,next=0,feedback='',audio={})
def score(r,p):return round((p['study']*r['weight']+p['play']*(100-r['weight']))/100,1)
def results(r):return sorted([dict(name=p['name'],team=p['team'],score=score(r,p),correct=p['correct'],attempts=p['attempts'],wrong=p['wrong']) for p in r['players'].values()],key=lambda p:-p['score'])
def finish(r):
 r['phase']='finished'; data=dict(time=time.strftime('%Y-%m-%d %H:%M UTC',time.gmtime()),mode=r['mode'],boss=r['boss'],players=results(r));
 with db() as c:c.execute('insert into history values (?,?)',(r['code'],json.dumps(data,ensure_ascii=False)))
def move(p,dx,dy,s,dt):
 n=math.hypot(dx,dy)
 if n:p['xy']=[max(15,min(W-15,p['xy'][0]+dx/n*s*dt)),max(15,min(H-15,p['xy'][1]+dy/n*s*dt))]
def dist(a,b):return math.dist(a['xy'],b['xy'])
def enemy(r,a,b):return r['mode']=='solo' or r['mode']=='team' and a['team']!=b['team']
def sound(p,k):
 e=p.setdefault('audio',{});e[k]=e.get(k,0)+1
def hit(a,b):
 if b['shield']:b['shield']=0;b['safe']=2;sound(b,'block');return
 n=min(40,b['play']);b['play']-=n;a['play']+=n;b.update(dead=3,mass=0,boost=0,split=0);sound(a,'eat');sound(b,'eaten')
def tick(r,dt):
 if r['phase']!='running':return
 old=r['left'];r['left']=max(0,old-dt);r['zone']=115*(1-r['left']/r['duration']) if r['shrink'] else 0
 ps=list(r['players'].values()); now=time.monotonic()
 for p in ps:
  for k in ['safe','boost','split','dead']:p[k]=max(0,p[k]-dt)
  if p['dead']:continue
  if p.get('wasdead'):p['xy']=spawn();p['safe']=3;p['wasdead']=False;sound(p,'revive')
  if now-p['seen']<1:move(p,p['dx'],p['dy'],260 if p['boost'] else 155 if p['split'] else 125,dt)
  z=r['zone'];x,y=p['xy'];rad=15+min(22,p['mass']/9)
  if z and not(z<x<W-z and z<y<H-z):move(p,W/2-x,H/2-y,95,dt);p['mass']=max(0,p['mass']-dt*8)
  for i,d in enumerate(r['dots']):
   if math.dist(p['xy'],d)<rad+4 or p['split'] and math.dist([x+35,y],d)<16:p['play']+=2;p['mass']+=1;r['dots'][i]=spawn()
  if r['mode']=='boss' and int(old/8)!=int(r['left']/8) and math.dist(p['xy'],[W/2,H/2])<130 and not p['safe']:
   if p['shield']:p['shield']=0;sound(p,'block')
   else:p['dead']=3;p['wasdead']=True;p['mass']=0;sound(p,'eaten')
 for i,a in enumerate(ps):
  for b in ps[i+1:]:
   if a['dead'] or b['dead'] or a['safe'] or b['safe'] or not enemy(r,a,b):continue
   big,small=sorted([a,b],key=lambda p:(bool(p['boost']),p['mass']),reverse=True);ra=15+min(22,big['mass']/9);rb=15+min(22,small['mass']/9)
   if dist(big,small)<ra+rb*.3 and (ra>rb*1.22 or big['boost']):hit(big,small);small['wasdead']=bool(small['dead'])
 if r['left']<=0 or r['mode']=='boss' and r['boss']<=0:finish(r)
def loop():
 last=time.monotonic()
 while True:
  time.sleep(.05);now=time.monotonic()
  with lock:
   for r in rooms.values():tick(r,min(.2,now-last))
  last=now
threading.Thread(target=loop,daemon=True).start()
def state(r,p,host):
 out={k:r[k] for k in ['code','phase','mode','duration','left','boss','zone','dots','weight']};out['round']=r.get('round','');out['players']=[dict(name=a['name'],team=a['team'],xy=a['xy'],mass=a['mass'],dead=a['dead'],safe=a['safe'],boost=a['boost'],shield=a['shield'],split=a['split'],score=score(r,a),id=a['public']) for i,a in r['players'].items()];out['ranking']=[{k:v for k,v in a.items() if k!='wrong'} for a in results(r)]
 if p:
  out['public']=p['public'];out['me']={k:p[k] for k in ['correct','attempts','combo','charges','waves','splits','shield','feedback','dead','wrong','audio']};out['q']={k:v for k,v in p['q'].items() if k!='answer'} if p['q'] and time.monotonic()>=p['next'] else None
 if host:out['bank']=r['bank'];out['shrink']=r['shrink'];out['results']=results(r) if r['phase']=='finished' else []
 return out
def action(a):
 op=a.get('op'); token=a.get('token');code=str(a.get('code','')).upper()
 if op=='create':
  bank=str(a.get('bank',''))[:100000];assert parse(bank),'題庫不足';code=secrets.token_hex(3).upper();token=secrets.token_urlsafe(24);r=dict(code=code,host=token,bank=bank,mode='solo',duration=120,weight=70,shrink=False,phase='lobby',players={},dots=[],left=0,boss=0,zone=0);rooms[code]=r;save(r);return dict(code=code,token=token)
 r=rooms.get(code);assert r,'房間不存在';host=token==r['host'];p=r['players'].get(token)
 if op=='join':
  assert r['phase']=='lobby','比賽已開始';assert len(r['players'])<40,'房間已滿';name=str(a.get('name','')).strip()[:24];assert name and all(x['name']!=name for x in r['players'].values()),'請輸入不重複的暱稱';token=secrets.token_urlsafe(24);p=dict(name=name,team=len(r['players'])%4,public=secrets.token_hex(8));reset(p);r['players'][token]=p;return dict(code=code,token=token)
 assert host or p,'身分驗證失敗'
 if op=='state':return state(r,p,host)
 if op in ['start','pause','resume','stop','reset','history','review']:
  assert host,'僅教師可操作'
  if op=='history':
   with db() as c:return [json.loads(x[0]) for x in c.execute('select data from history where code=? order by rowid desc limit 100',(code,))]
  if op=='start':
   assert r['phase'] in ['lobby','finished'] and r['players'],'需要玩家且比賽尚未開始';bank=str(a.get('bank',r['bank']))[:100000];qs=parse(bank);assert qs,'題庫不足';mode=a.get('mode','solo');assert mode in ['solo','team','boss'],'模式錯誤';r.update(bank=bank,qs=qs,mode=mode,duration=max(30,min(300,int(a.get('duration',120)))),weight=max(0,min(100,int(a.get('weight',70)))),shrink=bool(a.get('shrink')),phase='running',dots=[spawn() for _ in range(100)],zone=0,boss=len(r['players'])*250);r['left']=r['duration'];r['round']=secrets.token_hex(8);
   for x in r['players'].values():reset(x);ask(r,x)
   save(r)
  elif op=='pause' and r['phase']=='running':r['phase']='paused'
  elif op=='resume' and r['phase']=='paused':r['phase']='running'
  elif op=='stop' and r['phase'] in ['running','paused']:finish(r)
  elif op=='reset':
   assert r['phase'] in ['lobby','finished'],'請先結束比賽';r.update(phase='lobby',players={},dots=[],left=0,boss=0,zone=0)
  elif op=='review':
   assert r['phase']=='finished','請先結束比賽';wrong={w['text'] for x in r['players'].values() for w in x['wrong']};qs=[q for q in r['qs'] if q['text'] in wrong];assert qs,'沒有錯題';return {'bank':'\n'.join(','.join([q['text'],q['answer']]+[o for o in q['opts'] if o!=q['answer']]) for q in qs)}
  return state(r,p,host)
 assert p and r['phase']=='running','比賽尚未進行'
 if op=='move':
  p['dx']=max(-1,min(1,float(a.get('dx',0))));p['dy']=max(-1,min(1,float(a.get('dy',0))));p['seen']=time.monotonic()
 elif op=='answer':
  q=p['q'];assert q and a.get('id')==q['id'] and time.monotonic()>=p['next'],'題目已更新';v=a.get('value');assert v in q['opts'],'無效選項';p['attempts']+=1
  if v==q['answer']:
   p['correct']+=1;p['combo']+=1;p['study']+=30;p['mass']+=10;p['charges']=min(5,p['charges']+1);sound(p,'correct');p['feedback']='答對！+30 答題分';c=p['combo'];
   if c%2==0:p['shield']=1;sound(p,'shield')
   if c%3==0:p['waves']=min(3,p['waves']+1)
   if c%5==0:p['splits']=min(2,p['splits']+1)
   if r['mode']=='boss':r['boss']=max(0,r['boss']-35)
  else:sound(p,'wrong');p['combo']=0;p['wrong'].append(dict(text=q['text'],answer=q['answer'],chosen=v));p['feedback']='正解：'+q['answer']
  ask(r,p);p['next']=time.monotonic()+.7
 elif op=='skill' and not p['dead']:
  k=a.get('skill')
  if k=='dash' and p['charges'] and not p['boost']:p['charges']-=1;p['boost']=3;sound(p,'dash')
  if k=='split' and p['splits'] and not p['split']:p['splits']-=1;p['split']=8;sound(p,'split')
  if k=='wave' and p['waves']:
   p['waves']-=1;sound(p,'wave')
   if r['mode']=='boss':r['boss']=max(0,r['boss']-80)
   else:
    for b in r['players'].values():
     if b is not p and not b['dead'] and enemy(r,p,b) and dist(p,b)<145:
      if b['shield']:b['shield']=0;sound(b,'block')
      else:n=min(15,b['play']);b['play']-=n;p['play']+=n;b['mass']=max(0,b['mass']-12)
 return state(r,p,host)
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  path=self.path.split('?')[0];f=ROOT/('solo.html' if path=='/solo' else 'index.html');self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write(f.read_bytes())
 def do_POST(self):
  try:
   n=int(self.headers.get('Content-Length',0));assert 0<n<200000,'請求過大';a=json.loads(self.rfile.read(n));
   with lock:out=action(a)
   status=200
  except (AssertionError,ValueError,TypeError,KeyError) as e:status=400;out={'error':str(e)}
  self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(json.dumps(out,ensure_ascii=False).encode())
 def log_message(self,*args):pass
if __name__=='__main__':ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8000'))),Handler).serve_forever()
