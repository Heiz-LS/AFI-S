import csv, io, re, json, unicodedata
from datetime import datetime
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from collector import ALIASES, classify_opponent

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def allowed_url(url):
    u=urlsplit(url.strip()); h=u.hostname; p=u.path
    if u.scheme!='https' or u.username or u.password or u.port not in (None,443) or u.query: raise ValueError('Нужна прямая HTTPS-ссылка на файл')
    if h in ('football-data.co.uk','www.football-data.co.uk') and re.fullmatch(r'/mmz4281/\d{4}/[A-Z0-9]+\.csv',p): return url.split('#')[0], 'football-data'
    if h in ('github.com','raw.githubusercontent.com'):
        p=p.replace('/blob/','/').replace('/raw/','/')
        if re.fullmatch(r'/(?:statsbomb|hudl)/open-data/master/data/matches/\d+/\d+\.json',p,re.I): return 'https://raw.githubusercontent.com'+p,'statsbomb-open-data'
        if re.fullmatch(r'/oladeeayo/open-matchday/master/data/[\w-]+/results_\d{4}\.csv',p): return 'https://raw.githubusercontent.com'+p,'open-matchday'
    if h in ('whoscored.com','www.whoscored.com'): raise ValueError('WhoScored: прямой автоматический импорт недоступен. Используйте CSV или другой источник.')
    raise ValueError('Неподдерживаемая ссылка. Выберите CSV Football-Data, Open-Matchday или список матчей StatsBomb.')

def download(url):
    url,source=allowed_url(url)
    with build_opener(NoRedirect()).open(Request(url,headers={'User-Agent':'AFI/0.3','Accept':'*/*'}),timeout=20) as r:
        data=r.read(15_000_001)
    if len(data)>15_000_000: raise ValueError('Файл превышает 15 МБ')
    return data,source,url

def number(v):
    if v is None or str(v).strip()=='': return None
    try:
        f=float(v)
        if f>=0 and f<100000 and f.is_integer(): return int(f)
    except (ValueError,TypeError): pass
    return None

def date_iso(v):
    for fmt in ('%Y-%m-%d','%d/%m/%Y','%d/%m/%y','%d.%m.%Y'):
        try: return datetime.strptime(str(v).strip()[:10],fmt).date().isoformat()
        except ValueError: pass
    return None

def canonical(n):
    s=''.join(c for c in unicodedata.normalize('NFKD',str(n).casefold()) if not unicodedata.combining(c))
    s=re.sub(r'[^\w]+',' ',s).strip()
    return canonical(ALIASES[s]) if s in ALIASES else s

def rows_csv(raw):
    try: text=raw.decode('utf-8-sig')
    except UnicodeDecodeError: text=raw.decode('cp1252')
    try: dialect=csv.Sniffer().sniff(text[:8192],delimiters=',;\t')
    except csv.Error: raise ValueError('Не удалось определить разделитель CSV')
    reader=csv.DictReader(io.StringIO(text),dialect=dialect); fields=set(reader.fieldnames or [])
    if {'HomeTeam','AwayTeam','FTHG','FTAG'}<=fields: kind='football-data'
    elif {'home','away','ft_home','ft_away'}<=fields: kind='open-matchday'
    elif {'club','opponent','goals_for','goals_against'}<=fields: kind='afi-csv'
    else: raise ValueError('Неизвестный формат CSV')
    out=[]
    for r in reader:
        if kind=='afi-csv':
            home=str(r.get('is_home','')).lower() in ('1','true','yes'); gf=number(r.get('goals_for')); ga=number(r.get('goals_against')); d=date_iso(r.get('date')); club=r.get('club'); opp=r.get('opponent')
            if d and club and opp and gf is not None and ga is not None:
                out.append(dict(date=d,home=club if home else opp,away=opp if home else club,hg=gf if home else ga,ag=ga if home else gf,source=kind,manual=r))
            continue
        fd=kind=='football-data'; d=date_iso(r.get('Date' if fd else 'date')); h=r.get('HomeTeam' if fd else 'home'); a=r.get('AwayTeam' if fd else 'away'); hg=number(r.get('FTHG' if fd else 'ft_home')); ag=number(r.get('FTAG' if fd else 'ft_away'))
        if not (d and h and a and hg is not None and ag is not None): continue
        hs={}; ass={}
        for key,hk,ak in [('shots','HS','AS'),('target','HST','AST'),('red','HR','AR'),('yellow','HY','AY'),('corners','HC','AC'),('fouls','HF','AF'),('ht','HTHG','HTAG')]:
            hs[key]=number(r.get(hk if fd else ('ht_home' if key=='ht' else 'home_'+key))); ass[key]=number(r.get(ak if fd else ('ht_away' if key=='ht' else 'away_'+key)))
        out.append(dict(date=d,home=h,away=a,hg=hg,ag=ag,home_stats=hs,away_stats=ass,source=kind))
    ratings={}
    for r in sorted(out,key=lambda x:x['date']):
        h,a=canonical(r['home']),canonical(r['away']); rh,ra=ratings.get(h,1500),ratings.get(a,1500); r['delta']=rh-ra
        change=24*((1 if r['hg']>r['ag'] else 0 if r['hg']<r['ag'] else .5)-1/(1+10**((ra-rh)/400))); ratings[h]=rh+change; ratings[a]=ra-change
    return out

def statsbomb_rows(raw):
    out=[]
    for g in json.loads(raw):
        h=g.get('home_team',{}).get('home_team_name'); a=g.get('away_team',{}).get('away_team_name'); d=date_iso(g.get('match_date')); hg=number(g.get('home_score')); ag=number(g.get('away_score'))
        if h and a and d and hg is not None and ag is not None and g.get('match_status','available')=='available':
            out.append(dict(date=d,home=h,away=a,hg=hg,ag=ag,source='statsbomb-open-data',mid=int(g['match_id']),competition=g.get('competition',{}).get('competition_name','')))
    return out

def enrich(r):
    if r['source']!='statsbomb-open-data': return r
    from collector import fetch_json, STATSBOMB_BASE
    evs=fetch_json(f'{STATSBOMB_BASE}/events/{int(r["mid"])}.json')
    for side in ('home','away'):
        s={'shots':0,'target':0,'xg':0.0,'missed_penalties':0,'red':0}; known=True
        for ev in evs:
            if ev.get('team',{}).get('name')!=r[side] or ev.get('period',0)>4: continue
            shot=ev.get('shot') or {}; typ=ev.get('type',{}).get('name'); outcome=shot.get('outcome',{}).get('name')
            if typ=='Shot':
                s['shots']+=1; s['target']+=int(outcome in ('Goal','Saved','Saved to Post')); x=shot.get('statsbomb_xg'); known=known and isinstance(x,(int,float)); s['xg']+=x if isinstance(x,(int,float)) else 0
                s['missed_penalties']+=int(shot.get('type',{}).get('name')=='Penalty' and outcome!='Goal')
            card=(ev.get('foul_committed') or {}).get('card') or (ev.get('bad_behaviour') or {}).get('card') or {}; s['red']+=int(card.get('name') in ('Red Card','Second Yellow'))
        if not known:s['xg']=None
        r[side+'_stats']=s
    return r
