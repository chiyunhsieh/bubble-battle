import os, json, time, math, random, secrets, sqlite3, threading
import asyncio
from aiohttp import web, WSMsgType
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
def spawn():return [round(random.uniform(25,W-25),2),round(random.uniform(25,H-25),2)]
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
 p.update(xy=spawn(),study=0,play=0,correct=0,attempts=0,combo=0,charges=0,shield=0,waves=0,splits=0,split=0,shrunken=0,wavefx=0,origin=[0,0],boost=0,dead=0,safe=3,mass=0,dx=0,dy=0,seen=time.monotonic(),wrong=[],wasdead=False,deck=[],q=None,next=0,feedback='',audio={})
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
def radius(p):return (15+min(22,p['mass']/9))*(.62 if p['shrunken'] else 1)
def satellite(p):
 r=radius(p);sr=r*.85;return [max(sr,min(W-sr,p['xy'][0]+r+sr+5)),p['xy'][1]],sr
def hit(a,b):
 if b['shield']:b['shield']=0;b['safe']=2;sound(b,'block');return
 n=min(40,b['play']);b['play']-=n;a['play']+=n;b.update(dead=3,mass=0,boost=0,split=0,shrunken=0);sound(a,'eat');sound(b,'eaten')
def tick(r,dt):
 if r['phase']!='running':return
 old=r['left'];r['left']=max(0,old-dt);r['zone']=115*(1-r['left']/r['duration']) if r['shrink'] else 0
 ps=list(r['players'].values()); now=time.monotonic()
 for p in ps:
  for k in ['safe','boost','split','dead','shrunken','wavefx']:p[k]=max(0,p[k]-dt)
  if p['dead']:continue
  if p.get('wasdead'):p['xy']=spawn();p['safe']=3;p['wasdead']=False;sound(p,'revive')
  if now-p['seen']<1:move(p,p['dx'],p['dy'],260 if p['boost'] else 155 if p['split'] else 125,dt)
  z=r['zone'];x,y=p['xy'];rad=radius(p);sat,sr=satellite(p)
  if z and not(z<x<W-z and z<y<H-z):move(p,W/2-x,H/2-y,95,dt);p['mass']=max(0,p['mass']-dt*8)
  for i,d in enumerate(r['dots']):
   if math.dist(p['xy'],d)<rad+4 or p['split'] and math.dist(sat,d)<sr+4:p['play']+=2;p['mass']+=1;r['dots'][i]=spawn()
  if r['mode']=='boss' and int(old/8)!=int(r['left']/8) and math.dist(p['xy'],[W/2,H/2])<130 and not p['safe']:
   if p['shield']:p['shield']=0;sound(p,'block')
   else:p['dead']=3;p['wasdead']=True;p['mass']=0;sound(p,'eaten')
 for i,a in enumerate(ps):
  for b in ps[i+1:]:
   if a['dead'] or b['dead'] or a['safe'] or b['safe'] or not enemy(r,a,b):continue
   big,small=sorted([a,b],key=lambda p:(bool(p['boost']),p['mass']),reverse=True);ra=radius(big);rb=radius(small)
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
 out={k:r[k] for k in ['code','phase','mode','duration','left','boss','zone','dots','weight']};out['round']=r.get('round','');out['players']=[dict(name=a['name'],team=a['team'],xy=[round(v,2) for v in a['xy']],mass=a['mass'],dead=a['dead'],safe=a['safe'],boost=a['boost'],shield=a['shield'],split=a['split'],shrunken=a['shrunken'],wavefx=a['wavefx'],origin=a['origin'],score=score(r,a),id=a['public']) for i,a in r['players'].items()];out['ranking']=sorted([dict(name=a['name'],team=a['team'],score=score(r,a),correct=a['correct'],attempts=a['attempts']) for a in r['players'].values()],key=lambda a:-a['score'])
 if p:
  out['public']=p['public'];out['me']={k:p[k] for k in ['correct','attempts','combo','charges','waves','splits','shield','feedback','dead','audio']};out['me']['wrong']=p['wrong'] if r['phase']=='finished' else [];out['q']={k:v for k,v in p['q'].items() if k!='answer'} if p['q'] and time.monotonic()>=p['next'] else None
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
  if a.get('_fast'):return None
 elif op=='answer':
  q=p['q'];assert q and a.get('id')==q['id'] and time.monotonic()>=p['next'],'題目已更新';v=a.get('value');assert v in q['opts'],'無效選項';p['attempts']+=1
  if v==q['answer']:
   p['correct']+=1;p['combo']+=1;p['study']+=30;p['mass']+=10;p['charges']=min(5,p['charges']+1);sound(p,'correct');p['feedback']='答對！+30 答題分';c=p['combo'];
   if c%2==0:p['shield']=1;sound(p,'shield')
   if c%3==0:p['waves']=min(3,p['waves']+1)
   if c%5==0:p['splits']=min(2,p['splits']+1)
   if r['mode']=='boss':r['boss']=max(0,r['boss']-35)
  else:sound(p,'wrong');p['combo']=0;p['wrong'].append(dict(text=q['text'],answer=q['answer'],chosen=v));p['feedback']='正解：'+q['answer']
  ask(r,p);p['next']=time.monotonic()+.25
 elif op=='skill' and not p['dead']:
  k=a.get('skill')
  if k=='dash' and p['charges'] and not p['boost']:p['charges']-=1;p['boost']=3;sound(p,'dash')
  if k=='split' and p['splits'] and not p['split']:p['splits']-=1;p['split']=8;sound(p,'split')
  if k=='wave' and p['waves']:
   p['waves']-=1;p['wavefx']=.85;p['origin']=list(p['xy']);sound(p,'wave')
   if r['mode']=='boss':r['boss']=max(0,r['boss']-80)
   else:
    for b in r['players'].values():
     if b is not p and not b['dead'] and enemy(r,p,b) and dist(p,b)<180:
      if b['shield']:b['shield']=0;sound(b,'block')
      else:n=min(25,b['play']);b['play']-=n;p['play']+=n;b['mass']*=.35;b['shrunken']=4
 return state(r,p,host)
# One persistent connection per device; bounded snapshot rate, no polling queue.
clients=set()
def execute(a):
 try:
  with lock:return 200,action(a)
 except (AssertionError,ValueError,TypeError,KeyError) as e:return 400,{'error':str(e)}
async def api(request):
 try:a=await request.json();status,out=execute(a);return web.json_response(out,status=status)
 except (ValueError,TypeError):return web.json_response({'error':'Invalid request'},status=400)
async def page(request):
 f=ROOT/('solo.html' if request.path=='/solo' else 'index.html');return web.FileResponse(f,headers={'Cache-Control':'no-cache'})
async def websocket(request):
 ws=web.WebSocketResponse(heartbeat=20,max_msg_size=200000);await ws.prepare(request)
 client={'ws':ws,'auth':None,'sending':False};clients.add(ws)
 # Each socket has a single snapshot writer; slow clients skip frames rather than queue them.
 async def snapshots():
  while not ws.closed:
   await asyncio.sleep(.10 if client.get('phase')=='running' else .30)
   a=client['auth']
   if a:
    status,out=execute(dict(a,op='state'))
    if status==200:
     client['phase']=out['phase'];out.pop('bank',None);await ws.send_json({'type':'state','data':out},dumps=compact)
    else:await ws.send_json({'type':'error','error':out['error']});break
 task=asyncio.create_task(snapshots())
 try:
  async for msg in ws:
   if msg.type!=WSMsgType.TEXT:continue
   try:
    a=json.loads(msg.data);op=a.get('op');rid=a.get('rid')
    if op=='bind':
     status,out=execute(dict(a,op='state'))
     if status==200:client['auth']={k:a[k] for k in ['code','token']};client['phase']=out['phase']
    elif not client['auth']:status,out=400,{'error':'Not authenticated'}
    elif op=='ping':status,out=200,{'pong':True}
    else:
     a.update(client['auth']);a['_fast']=op=='move';status,out=execute(a)
    if rid is not None:await ws.send_json({'type':'reply','rid':rid,'status':status,'data':out},dumps=compact)
   except (ValueError,TypeError,KeyError,AttributeError):continue
 finally:
  task.cancel();clients.discard(ws)
  try:await task
  except (asyncio.CancelledError,ConnectionError):pass
 return ws
def compact(obj):return json.dumps(obj,ensure_ascii=False,separators=(',',':'))
if __name__=='__main__':
 app=web.Application(client_max_size=200000);app.router.add_get('/',page);app.router.add_get('/solo',page);app.router.add_post('/api',api);app.router.add_get('/ws',websocket);web.run_app(app,host='0.0.0.0',port=int(os.getenv('PORT','8000')),access_log=None)
