from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path
import sqlite3, json, csv, io, hashlib, os, secrets, time, hmac, threading, shutil
from collector import LEAGUES, season_codes, fetch_open_matchday, resolve_team, auto_level_history, classify_opponent, stats_for_side, norm

BASE = Path(__file__).parent
DATA_DIR = Path(os.environ.get('AFI_DATA_DIR', str(BASE)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB = DATA_DIR / 'afi.db'
# On first hosted launch, seed the persistent volume from the bundled database.
if DB != BASE / 'afi.db' and not DB.exists() and (BASE / 'afi.db').exists():
    shutil.copy2(BASE / 'afi.db', DB)
app = FastAPI(title='Anomaly Football Index', version='0.7', docs_url=None, redoc_url=None, openapi_url=None)

DEFAULT_CLUBS = [
 ('Манчестер Юнайтед',31),('Атлетико Мадрид',11),('Ювентус',15),('Боруссия Дортмунд',8),('ПСЖ',8),
 ('Манчестер Сити',8),('Барселона',2),('Милан',15),('Бавария Мюнхен',6),('Арсенал',27),
 ('Реал Мадрид',8),('Интер Милан',10),('Челси',14),('Наполи',23),('Ливерпуль',11),('Рома',11),('Тоттенхэм Хотспур',18)
]
DEFAULT_CRITERIA = [
 {'key':'loss_equal','name':'Поражение от равного соперника','points':0.5,'category':'Соперник','enabled':True},
 {'key':'loss_stronger','name':'Поражение от более сильного соперника','points':0.2,'category':'Соперник','enabled':True},
 {'key':'loss_weaker','name':'Поражение от более слабого соперника','points':1.0,'category':'Соперник','enabled':True},
 {'key':'loss_underdog','name':'Поражение от явного аутсайдера','points':2.0,'category':'Соперник','enabled':True},
 {'key':'draw_underdog','name':'Ничья с явным аутсайдером','points':0.7,'category':'Соперник','enabled':True},
 {'key':'home_loss','name':'Поражение на домашнем стадионе','points':0.3,'category':'Результат','enabled':True},
 {'key':'heavy_loss','name':'Поражение с разницей 3+ мяча','points':0.8,'category':'Результат','enabled':True},
 {'key':'blown_lead','name':'Упущено преимущество в 2 мяча','points':0.7,'category':'Результат','enabled':True},
 {'key':'missed_penalty','name':'Нереализованный пенальти','points':0.3,'category':'Индивидуальные события','enabled':True},
 {'key':'red_card','name':'Красная карточка','points':0.4,'category':'Индивидуальные события','enabled':True},
 {'key':'own_goal','name':'Автогол','points':0.3,'category':'Индивидуальные события','enabled':True},
 {'key':'error_goal','name':'Ошибка, приведшая к голу','points':0.4,'category':'Индивидуальные события','enabled':True},
 {'key':'xg_loss','name':'Поражение при преимуществе xG более 1,0','points':0.5,'category':'Статистика','enabled':True},
 {'key':'man_advantage_loss','name':'Поражение в численном большинстве','points':0.6,'category':'Статистика','enabled':True},
 {'key':'zero_sot','name':'Ноль ударов в створ','points':0.4,'category':'Статистика','enabled':True},
 {'key':'big_chances_missed','name':'Каждый нереализованный явный момент','points':0.1,'category':'Статистика','enabled':True},
]
DEFAULT_TOURNAMENTS = {'Товарищеский матч':0.0,'Национальный суперкубок':0.5,'Кубок лиги':0.6,'Национальный кубок':0.8,'Национальный чемпионат':1.0,'Лига конференций':1.0,'Лига Европы':1.2,'Лига чемпионов':1.5,'Плей-офф Лиги чемпионов':1.75,'Финал Лиги чемпионов':2.0}

def conn():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def init_db():
    with conn() as c:
        c.execute('CREATE TABLE IF NOT EXISTS clubs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, initial_score REAL NOT NULL DEFAULT 0)')
        c.execute('CREATE TABLE IF NOT EXISTS matches (id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, club_id INTEGER NOT NULL, opponent TEXT NOT NULL, result TEXT NOT NULL, goals_for INTEGER DEFAULT 0, goals_against INTEGER DEFAULT 0, opponent_level TEXT NOT NULL, tournament TEXT NOT NULL, is_home INTEGER DEFAULT 0, events TEXT NOT NULL, big_chances_missed INTEGER DEFAULT 0, base_points REAL NOT NULL, multiplier REAL NOT NULL, total_points REAL NOT NULL, notes TEXT DEFAULT "", FOREIGN KEY(club_id) REFERENCES clubs(id))')
        c.execute('CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        c.execute('''CREATE TABLE IF NOT EXISTS manual_adjustments (id INTEGER PRIMARY KEY AUTOINCREMENT, club_id INTEGER NOT NULL, amount REAL NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), is_void INTEGER NOT NULL DEFAULT 0, voided_at TEXT, FOREIGN KEY(club_id) REFERENCES clubs(id))''')
        c.execute("CREATE TABLE IF NOT EXISTS awc_players (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, club TEXT NOT NULL, UNIQUE(name COLLATE NOCASE, club COLLATE NOCASE))")
        c.execute("CREATE TABLE IF NOT EXISTS awc_performances (id INTEGER PRIMARY KEY AUTOINCREMENT, player_id INTEGER NOT NULL REFERENCES awc_players(id), date TEXT NOT NULL, opponent TEXT NOT NULL, tournament TEXT NOT NULL, description TEXT NOT NULL, points INTEGER NOT NULL, is_void INTEGER NOT NULL DEFAULT 0)")
        c.execute("CREATE INDEX IF NOT EXISTS awc_performance_player ON awc_performances(player_id)")
        for table in ('matches','manual_adjustments'):
            if 'public_hidden' not in {r[1] for r in c.execute(f'PRAGMA table_info({table})')}:
                c.execute(f'ALTER TABLE {table} ADD COLUMN public_hidden INTEGER NOT NULL DEFAULT 0')
        cols={r[1] for r in c.execute('PRAGMA table_info(matches)')}
        for name,decl in [('source','TEXT DEFAULT \"manual\"'),('external_id','TEXT'),('stats','TEXT DEFAULT \"{}\"'),('source_url','TEXT DEFAULT \"\"'),('data_quality','TEXT DEFAULT \"manual\"')]:
            if name not in cols: c.execute(f'ALTER TABLE matches ADD COLUMN {name} {decl}')
        if 'point_details' not in cols: c.execute('ALTER TABLE matches ADD COLUMN point_details TEXT')
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_matches_external ON matches(source,external_id) WHERE external_id IS NOT NULL')
        if c.execute('SELECT COUNT(*) FROM clubs').fetchone()[0]==0:
            c.executemany('INSERT INTO clubs(name,initial_score) VALUES (?,?)',DEFAULT_CLUBS)
        for k,v in [('criteria',DEFAULT_CRITERIA),('tournaments',DEFAULT_TOURNAMENTS)]:
            c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',(k,json.dumps(v,ensure_ascii=False)))
        # Requested example adjustment: seed exactly once, without duplicating on restarts.
        if not c.execute("SELECT 1 FROM settings WHERE key='v021_seed_adjustment'").fetchone():
            mu=c.execute('SELECT id FROM clubs WHERE name=?',('Манчестер Юнайтед',)).fetchone()
            if mu:
                c.execute('INSERT INTO manual_adjustments(club_id,amount,reason) VALUES (?,?,?)',(mu['id'],1.5,'Ручная корректировка'))
            c.execute("INSERT INTO settings(key,value) VALUES ('v021_seed_adjustment','1')")

init_db()
app.mount('/static',StaticFiles(directory=BASE/'static'),name='static')

class ClubIn(BaseModel): name:str=Field(min_length=1,max_length=80); initial_score:float=0
class MatchIn(BaseModel):
    date:str=''; club_id:int; opponent:str=Field(min_length=1); result:str; goals_for:int=0; goals_against:int=0
    opponent_level:str='equal'; tournament:str='Национальный чемпионат'; is_home:bool=False
    events:list[str]=[]; big_chances_missed:int=0; notes:str=''
class AdjustmentIn(BaseModel): club_id:int; operation:str; amount:float=Field(gt=0,le=1000000); reason:str=Field(min_length=1,max_length=300)
class CriteriaIn(BaseModel): criteria:list[dict]
class TournamentIn(BaseModel): tournaments:dict[str,float]

SESSION_TTL = 12 * 60 * 60
COOKIE = 'afi_session'
_sessions = {}
_attempts = {}
_auth_lock = threading.Lock()
_password = os.environ.get('AFI_ADMIN_PASSWORD', 'oleg123')
_username = os.environ.get('AFI_ADMIN_USERNAME', 'Oleg')
if os.environ.get('RAILWAY_ENVIRONMENT_NAME') and not os.environ.get('AFI_ADMIN_PASSWORD'):
    raise RuntimeError('Set AFI_ADMIN_PASSWORD in Railway Variables before deploying.')
_salt = secrets.token_bytes(32)
_password_hash = hashlib.scrypt(_password.encode(), salt=_salt, n=16384, r=8, p=1)
del _password

def authenticated(request):
    token = request.cookies.get(COOKIE, '')
    with _auth_lock:
        return bool(token and _sessions.get(token, 0) > time.monotonic())

def same_origin(request):
    origin = request.headers.get('origin')
    if not origin:
        return request.headers.get('sec-fetch-site') not in ('cross-site', 'same-site')
    expected = os.environ.get('AFI_PUBLIC_ORIGIN', str(request.base_url).rstrip('/'))
    return origin.rstrip('/') == expected.rstrip('/')

@app.middleware('http')
async def access_control(request: Request, call_next):
    path, method = request.url.path, request.method
    public = (method in ('GET','HEAD') and path in ('/','/login','/api/public','/api/session','/api/awc')) or (path == '/api/login' and method == 'POST')
    if path == '/admin' and not authenticated(request):
        return RedirectResponse('/login', status_code=303)
    if path.startswith('/api/') and not public and not authenticated(request):
        return JSONResponse({'detail':'Требуется вход'}, status_code=401)
    if path.startswith('/api/') and method not in ('GET','HEAD','OPTIONS') and not same_origin(request):
        return JSONResponse({'detail':'Запрос отклонён'}, status_code=403)
    response = await call_next(request)
    if path.startswith('/api/') or path in ('/admin','/login','/'):
        response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response

class LoginIn(BaseModel):
    username: str = Field(max_length=128)
    password: str = Field(max_length=256)

@app.get('/')
def home(): return FileResponse(BASE/'pages'/'public.html')

@app.get('/admin')
def admin(): return FileResponse(BASE/'pages'/'admin.html')

@app.get('/login')
def login_page(request: Request):
    if authenticated(request): return RedirectResponse('/admin', status_code=303)
    return FileResponse(BASE/'pages'/'login.html')

@app.get('/api/session')
def session(request: Request): return {'authenticated':authenticated(request)}

@app.post('/api/login')
def login(payload: LoginIn, request: Request):
    now = time.monotonic()
    ip = request.client.host if request.client else 'unknown'
    with _auth_lock:
        for k, v in list(_attempts.items()):
            if v[1] <= now: _attempts.pop(k, None)
        count, expiry = _attempts.get(ip, (0, now+300))
        if count >= 5: raise HTTPException(429, 'Слишком много попыток. Повторите через 5 минут.')
        _attempts[ip] = (count+1, expiry)
    valid = hmac.compare_digest(hashlib.scrypt(payload.password.encode(), salt=_salt, n=16384, r=8, p=1), _password_hash)
    if not (valid and hmac.compare_digest(payload.username.encode(), _username.encode())):
        raise HTTPException(401, 'Неверный логин или пароль')
    token = secrets.token_urlsafe(32)
    with _auth_lock:
        _attempts.pop(ip, None)
        for k, v in list(_sessions.items()):
            if v <= now: _sessions.pop(k, None)
        _sessions.pop(request.cookies.get(COOKIE, ''), None)
        _sessions[token] = now + SESSION_TTL
    response = JSONResponse({'ok':True})
    response.set_cookie(COOKIE, token, max_age=SESSION_TTL, httponly=True, samesite='strict', secure=request.url.scheme=='https' or os.environ.get('AFI_SECURE_COOKIE')=='1')
    return response

@app.post('/api/logout')
def logout(request: Request):
    with _auth_lock: _sessions.pop(request.cookies.get(COOKIE,''), None)
    response=JSONResponse({'ok':True})
    response.delete_cookie(COOKIE)
    return response

def public_match(m, criteria=None):
    keys=('id','date','club','opponent','goals_for','goals_against','tournament','total_points','result','is_home','opponent_level','base_points','multiplier','source','big_chances_missed','notes')
    out={k:m.get(k) for k in keys}
    out['notes']=m.get('notes') or ''
    # Keep every numeric statistic stored for the match. The public UI selects
    # the fields it understands, while retaining aliases prevents data loss.
    stats=m.get('stats') or {}
    if not isinstance(stats,dict): stats={}
    out['stats']={k:v for k,v in stats.items() if isinstance(v,(int,float)) and not isinstance(v,bool)}
    try: details=json.loads(m.get('point_details') or 'null')
    except (ValueError,TypeError): details=None
    names={x['key']:x for x in (criteria or DEFAULT_CRITERIA)}
    from types import SimpleNamespace
    counts=factor_counts(SimpleNamespace(**m))
    # Older records may predate point_details snapshots. Rebuild their visible
    # breakdown from the match events and the currently configured criteria.
    if not isinstance(details,list):
        details=[{'name':names[k]['name'],'count':n,'points':round(float(names[k]['points'])*n,4)}
                 for k,n in counts.items() if k in names and names[k].get('enabled',True)]
    out['point_details']=details
    out['factors']=[{'name':names.get(k,{}).get('name','Дополнительный критерий'),
                     'count':n,
                     'points':round(float(names[k]['points'])*n,4) if k in names and names[k].get('enabled',True) else None}
                    for k,n in counts.items()]
    return out

@app.get('/api/public')
def public_data():
    data=bootstrap()
    fields=lambda row, keys: {k:row.get(k) for k in keys}
    return {'clubs':[fields(c,('id','name','initial_score','added','score')) for c in data['clubs']],
            'matches':[public_match(m, data['criteria']) for m in data['matches'] if not m.get('public_hidden')],
            'adjustments':[fields(a,('id','club','amount','reason','created_at','is_void','voided_at')) for a in data['adjustments'] if not a.get('public_hidden')]}


class HistoryVisibilityIn(BaseModel):
    hidden: bool

@app.put('/api/history/visibility/{kind}/{entry_id}')
def history_visibility(kind: str, entry_id: int, payload: HistoryVisibilityIn):
    table = {'matches':'matches','adjustments':'manual_adjustments'}.get(kind)
    if table is None: raise HTTPException(400,'Неизвестный тип записи')
    with conn() as c:
        cur = c.execute(f'UPDATE {table} SET public_hidden=? WHERE id=?',(int(payload.hidden),entry_id))
        if not cur.rowcount: raise HTTPException(404,'Запись не найдена')
    return {'ok':True}

@app.post('/api/history/clear/{kind}')
def clear_public_history(kind: str):
    tables = {'all':('matches','manual_adjustments'),'adjustments':('manual_adjustments',),'matches':('matches',)}.get(kind)
    if tables is None: raise HTTPException(400,'Неизвестный тип записей')
    with conn() as c:
        count = sum(c.execute(f'UPDATE {table} SET public_hidden=1 WHERE public_hidden=0').rowcount for table in tables)
    return {'ok':True,'hidden':count}

@app.get('/api/bootstrap')
def bootstrap():
    with conn() as c:
        clubs=[dict(r) for r in c.execute('SELECT * FROM clubs ORDER BY name')]
        criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0])
        tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        matches=[dict(r) for r in c.execute('SELECT m.*,cl.name club FROM matches m JOIN clubs cl ON cl.id=m.club_id ORDER BY m.date DESC,m.id DESC')]
        adjustments=[dict(r) for r in c.execute('SELECT a.*,cl.name club FROM manual_adjustments a JOIN clubs cl ON cl.id=a.club_id ORDER BY a.id DESC')]
    for m in matches:
        m['events']=json.loads(m['events'])
        try: m['stats']=json.loads(m.get('stats') or '{}')
        except Exception: m['stats']={}
    totals={r['club_id']:r['sum'] for r in _totals()}
    manual={r['club_id']:r['sum'] for r in _adjustment_totals()}
    for club in clubs:
        club['match_added']=round(totals.get(club['id'],0),2); club['manual_added']=round(manual.get(club['id'],0),2)
        club['score']=round(club['initial_score']+totals.get(club['id'],0)+manual.get(club['id'],0),2); club['added']=round(totals.get(club['id'],0)+manual.get(club['id'],0),2)
    clubs.sort(key=lambda x:(x['score'],x['name'].casefold(),x['id']))
    return {'clubs':clubs,'matches':matches,'adjustments':adjustments,'criteria':criteria,'tournaments':tournaments,'version':'0.7'}

def _totals():
    with conn() as c: return [dict(r) for r in c.execute('SELECT club_id,COALESCE(SUM(total_points),0) sum FROM matches GROUP BY club_id')]

def _adjustment_totals():
    with conn() as c: return [dict(r) for r in c.execute('SELECT club_id,COALESCE(SUM(amount),0) sum FROM manual_adjustments WHERE is_void=0 GROUP BY club_id')]

def factor_counts(m):
    keys=[]
    if m.result=='L':
        keys.append({'stronger':'loss_stronger','equal':'loss_equal','weaker':'loss_weaker','underdog':'loss_underdog'}.get(m.opponent_level))
        if m.is_home: keys.append('home_loss')
        if m.goals_against-m.goals_for>=3: keys.append('heavy_loss')
    elif m.result=='D' and m.opponent_level=='underdog': keys.append('draw_underdog')
    keys.extend(m.events or [])
    from collections import Counter
    counts=Counter(k for k in keys if k)
    if m.big_chances_missed: counts['big_chances_missed']+=m.big_chances_missed
    return counts

def calc(m, criteria, tournaments):
    bykey={x['key']:x for x in criteria if x.get('enabled',True)}
    counts=factor_counts(m)
    points=sum(float(bykey[k]['points'])*n for k,n in counts.items() if k in bykey)
    mult=float(tournaments.get(m.tournament,1.0))
    return round(points,4),mult,round(points*mult,4)

def snapshot(c, match_id, m, criteria):
    bykey={x['key']:x for x in criteria if x.get('enabled',True)}
    details=[dict(name=bykey[k]['name'],count=n,points=round(float(bykey[k]['points'])*n,4)) for k,n in factor_counts(m).items() if k in bykey]
    c.execute('UPDATE matches SET point_details=? WHERE id=?',(json.dumps(details,ensure_ascii=False),match_id))

@app.post('/api/clubs')
def add_club(x:ClubIn):
    try:
        with conn() as c: cur=c.execute('INSERT INTO clubs(name,initial_score) VALUES (?,?)',(x.name.strip(),x.initial_score)); return {'id':cur.lastrowid}
    except sqlite3.IntegrityError: raise HTTPException(409,'Клуб с таким названием уже существует')

@app.delete('/api/clubs/{club_id}')
def delete_club(club_id:int):
    with conn() as c:
        if c.execute('SELECT COUNT(*) FROM matches WHERE club_id=?',(club_id,)).fetchone()[0]: raise HTTPException(409,'Нельзя удалить клуб с историей матчей')
        c.execute('DELETE FROM clubs WHERE id=?',(club_id,))
    return {'ok':True}

@app.post('/api/matches')
def add_match(m:MatchIn):
    if m.result not in ('W','D','L'): raise HTTPException(400,'Некорректный результат')
    with conn() as c:
        if not c.execute('SELECT id FROM clubs WHERE id=?',(m.club_id,)).fetchone(): raise HTTPException(404,'Клуб не найден')
        criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0]); tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        base,mult,total=calc(m,criteria,tournaments)
        cur=c.execute('INSERT INTO matches(date,club_id,opponent,result,goals_for,goals_against,opponent_level,tournament,is_home,events,big_chances_missed,base_points,multiplier,total_points,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
          (m.date,m.club_id,m.opponent,m.result,m.goals_for,m.goals_against,m.opponent_level,m.tournament,int(m.is_home),json.dumps(m.events),m.big_chances_missed,base,mult,total,m.notes))
        snapshot(c,cur.lastrowid,m,criteria)
    return {'id':cur.lastrowid,'base_points':base,'multiplier':mult,'total_points':total}

class MatchNotesIn(BaseModel):
    notes: str = Field(max_length=20000)

@app.put('/api/matches/{match_id}/notes')
def update_match_notes(match_id: int, payload: MatchNotesIn):
    with conn() as c:
        cur=c.execute('UPDATE matches SET notes=? WHERE id=?',(payload.notes,match_id))
        if not cur.rowcount: raise HTTPException(404,'Матч не найден')
    return {'ok':True}

@app.post('/api/adjustments')
def add_adjustment(x:AdjustmentIn):
    if x.operation not in ('add','subtract'): raise HTTPException(400,'Операция должна быть add или subtract')
    amount=round(x.amount if x.operation=='add' else -x.amount,2)
    with conn() as c:
        if not c.execute('SELECT 1 FROM clubs WHERE id=?',(x.club_id,)).fetchone(): raise HTTPException(404,'Клуб не найден')
        cur=c.execute('INSERT INTO manual_adjustments(club_id,amount,reason) VALUES (?,?,?)',(x.club_id,amount,x.reason.strip()))
    return {'id':cur.lastrowid,'amount':amount}

@app.delete('/api/adjustments/{adjustment_id}')
def void_adjustment(adjustment_id:int):
    with conn() as c:
        row=c.execute('SELECT is_void FROM manual_adjustments WHERE id=?',(adjustment_id,)).fetchone()
        if not row: raise HTTPException(404,'Операция не найдена')
        if row['is_void']: raise HTTPException(409,'Операция уже отменена')
        c.execute("UPDATE manual_adjustments SET is_void=1,voided_at=datetime('now','localtime') WHERE id=?",(adjustment_id,))
    return {'ok':True,'message':'Корректировка отменена; запись сохранена в журнале'}

@app.delete('/api/matches/{match_id}')
def delete_match(match_id:int):
    with conn() as c: c.execute('DELETE FROM matches WHERE id=?',(match_id,))
    return {'ok':True}

@app.put('/api/criteria')
def save_criteria(x:CriteriaIn):
    for item in x.criteria:
        if not item.get('key') or not item.get('name') or float(item.get('points',0))<0: raise HTTPException(400,'Проверьте критерии и значения баллов')
    with conn() as c: c.execute('UPDATE settings SET value=? WHERE key="criteria"',(json.dumps(x.criteria,ensure_ascii=False),))
    return {'ok':True}

@app.put('/api/tournaments')
def save_tournaments(x:TournamentIn):
    if any(float(v)<0 for v in x.tournaments.values()): raise HTTPException(400,'Множители не могут быть отрицательными')
    with conn() as c: c.execute('UPDATE settings SET value=? WHERE key="tournaments"',(json.dumps(x.tournaments,ensure_ascii=False),))
    return {'ok':True}

@app.get('/api/export.csv')
def export_csv():
    data=bootstrap(); out=io.StringIO(); w=csv.writer(out,delimiter=';'); w.writerow(['date','club','opponent','result','goals_for','goals_against','opponent_level','tournament','is_home','events','big_chances_missed','base_points','multiplier','total_points','notes'])
    for m in data['matches']: w.writerow([m.get(k,'') for k in ['date','club','opponent','result','goals_for','goals_against','opponent_level','tournament','is_home']]+[','.join(m['events']),m['big_chances_missed'],m['base_points'],m['multiplier'],m['total_points'],m['notes']])
    return StreamingResponse(iter([ '\ufeff'+out.getvalue() ]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=afi_matches.csv'})

@app.post('/api/import.csv')
async def import_csv(file:UploadFile=File(...)):
    raw=(await file.read()).decode('utf-8-sig'); reader=csv.DictReader(io.StringIO(raw),delimiter=';'); count=0
    data=bootstrap(); ids={c['name']:c['id'] for c in data['clubs']}
    for row in reader:
        name=(row.get('club') or '').strip()
        if name not in ids: continue
        try:
            m=MatchIn(date=row.get('date',''),club_id=ids[name],opponent=row['opponent'],result=row['result'],goals_for=int(row.get('goals_for') or 0),goals_against=int(row.get('goals_against') or 0),opponent_level=row.get('opponent_level') or 'equal',tournament=row.get('tournament') or 'Национальный чемпионат',is_home=row.get('is_home','').lower() in ('1','true','yes'),events=[x for x in (row.get('events') or '').split(',') if x],big_chances_missed=int(row.get('big_chances_missed') or 0),notes=row.get('notes') or '')
            add_match(m); count+=1
        except Exception: continue
    return {'imported':count}


@app.get('/api/collector/catalog')
def collector_catalog():
    return {'provider':'open-matchday','leagues':LEAGUES,'seasons':season_codes(),
      'sources':[{'id':'open-matchday','name':'open-matchday CSV','kind':'results_stats','automatic':True,'note':'Ежедневно обновляемые результаты; расширенная статистика доступна не для всех лиг.'},
                 {'id':'statsbomb-open-data','name':'StatsBomb Open Data','kind':'events_xg','automatic':True,'note':'Отдельные турниры и сезоны; xG по ударам и событийная статистика.'}],
      'disclaimer':'Источники не являются WhoScored. Пропущенные значения остаются пустыми, а не превращаются в нули.'}

@app.post('/api/collector/preview')
def collector_preview(payload:dict):
    league=payload.get('league'); season=payload.get('season')
    if league not in [x['code'] for x in LEAGUES]: raise HTTPException(400,'Неизвестная лига')
    if not isinstance(season,str) or not season.isdigit() or len(season)!=4: raise HTTPException(400,'Некорректный сезон, например 2627')
    try: rows,url=fetch_open_matchday(league,season)
    except Exception as e: raise HTTPException(502,f'Источник временно недоступен: {e}')
    with conn() as c: clubs=[r['name'] for r in c.execute('SELECT name FROM clubs')]
    names=set()
    for r in rows:
        for side in ('home','away'):
            name=resolve_team(r.get(side,''),clubs)
            if name:names.add(name)
    return {'url':url,'rows':len(rows),'tracked_clubs':sorted(names),'matched_rows':sum(1 for r in rows if resolve_team(r.get('home',''),clubs) or resolve_team(r.get('away',''),clubs)), 'sample':rows[:3]}

@app.post('/api/collector/sync')
def collector_sync(payload:dict):
    league=payload.get('league'); season=payload.get('season')
    if league not in [x['code'] for x in LEAGUES]: raise HTTPException(400,'Неизвестная лига')
    if not isinstance(season,str) or not season.isdigit() or len(season)!=4: raise HTTPException(400,'Некорректный сезон')
    try: rows,url=fetch_open_matchday(league,season)
    except Exception as e: raise HTTPException(502,f'Не удалось получить CSV: {e}')
    rows=auto_level_history(rows)
    inserted=updated=skipped=0; imported_clubs=set()
    with conn() as c:
        club_rows=[dict(r) for r in c.execute('SELECT id,name FROM clubs')]
        by_name={r['name']:r['id'] for r in club_rows}
        criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0]); tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        for r in rows:
            try:
                home=resolve_team(r.get('home',''),by_name.keys()); away=resolve_team(r.get('away',''),by_name.keys())
                if not home and not away: skipped+=1; continue
                if r.get('ft_home') in ('',None) or r.get('ft_away') in ('',None): skipped+=1; continue
                hg,ag=int(r['ft_home']),int(r['ft_away'])
                date=(r.get('date') or '')[:10]
                for club,opp,side,gf,ga in [(home,away,'home',hg,ag),(away,home,'away',ag,hg)]:
                    if not club: continue
                    club_id=by_name[club]; imported_clubs.add(club)
                    result='W' if gf>ga else 'L' if gf<ga else 'D'
                    delta=(r.get('_elo_home',1500)-r.get('_elo_away',1500)) * (1 if side=='home' else -1)
                    level=classify_opponent(delta)
                    stats=stats_for_side(r,side)
                    ht_for=int(r.get('ht_home') or 0) if side=='home' else int(r.get('ht_away') or 0)
                    ht_against=int(r.get('ht_away') or 0) if side=='home' else int(r.get('ht_home') or 0)
                    stats['ht_goals_for']=ht_for if r.get('ht_home') not in (None,'') and r.get('ht_away') not in (None,'') else None
                    stats['ht_goals_against']=ht_against if stats['ht_goals_for'] is not None else None
                    events=[]
                    if result!='W' and ht_for-ht_against>=2: events.append('blown_lead')
                    if result=='L' and stats.get('red') and stats['red']>0: events.append('red_card')
                    if result=='L' and stats.get('target')==0: events.append('zero_sot')
                    # No xG or missed big chances are invented where source does not supply them.
                    mult=float(tournaments.get('Национальный чемпионат',1.0))
                    class Obj: pass
                    m=Obj(); m.result=result; m.opponent_level=level; m.is_home=(side=='home'); m.goals_for=gf; m.goals_against=ga; m.events=events; m.big_chances_missed=0; m.tournament='Национальный чемпионат'
                    base,mult,total=calc(m,criteria,tournaments)
                    ext=f"open-matchday:{league}:{season}:{date}:{norm(r.get('home'))}:{norm(r.get('away'))}:{side}"
                    exists=c.execute('SELECT id FROM matches WHERE source=? AND external_id=?',('open-matchday',ext)).fetchone()
                    vals=(date,club_id,opp or r['away' if side=='home' else 'home'],result,gf,ga,level,'Национальный чемпионат',int(side=='home'),json.dumps(events),0,base,mult,total,
                          f"Автоимпорт. Elo-разница до матча: {delta:.1f}. Источник: open-matchday. Уровень соперника рассчитан внутренней Elo-моделью по матчам выбранного сезона.", 'open-matchday',ext,json.dumps(stats,ensure_ascii=False),url,'partial')
                    if not exists and duplicate(c,MatchIn(date=date,club_id=club_id,opponent=vals[2],result=result,is_home=side=='home')):
                        skipped+=1; continue
                    if exists:
                        # Keep user-reviewed/manual matches untouched; update only records owned by this connector.
                        c.execute('UPDATE matches SET date=?,club_id=?,opponent=?,result=?,goals_for=?,goals_against=?,opponent_level=?,tournament=?,is_home=?,events=?,big_chances_missed=?,base_points=?,multiplier=?,total_points=?,notes=?,stats=?,source_url=?,data_quality=? WHERE id=?',vals[:15]+(vals[17],vals[18],vals[19],exists['id']))
                        snapshot(c,exists['id'],m,criteria)
                        updated+=1
                    else:
                        c.execute('INSERT INTO matches(date,club_id,opponent,result,goals_for,goals_against,opponent_level,tournament,is_home,events,big_chances_missed,base_points,multiplier,total_points,notes,source,external_id,stats,source_url,data_quality) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',vals)
                        snapshot(c,c.execute('SELECT last_insert_rowid()').fetchone()[0],m,criteria)
                        inserted+=1
            except (ValueError,TypeError,KeyError): skipped+=1
    return {'inserted':inserted,'updated':updated,'skipped':skipped,'clubs':sorted(imported_clubs),'source_url':url,'source':'open-matchday','note':'Импортируются только клубы, уже присутствующие в рейтинге. Elo рассчитывается из истории матчей выбранного сезона; ранние матчи начинаются с нейтральных 1500.'}

@app.get('/api/collector/status')
def collector_status():
    with conn() as c:
        rows=[dict(r) for r in c.execute("SELECT source,COUNT(*) count,MAX(date) latest FROM matches GROUP BY source")]
    return {'sources':rows,'available':True}

@app.get('/api/collector/statsbomb/catalog')
def statsbomb_catalog():
    from collector import fetch_json, STATSBOMB_BASE
    try: comps=fetch_json(f'{STATSBOMB_BASE}/competitions.json')
    except Exception as e: raise HTTPException(502,f'StatsBomb Open Data недоступен: {e}')
    return {'competitions':[{'competition_id':x.get('competition_id'),'season_id':x.get('season_id'),'competition':x.get('competition_name'),'season':x.get('season_name'),'country':x.get('country_name')} for x in comps]}

@app.post('/api/collector/statsbomb/sync')
def statsbomb_sync(payload:dict):
    from collector import fetch_json, STATSBOMB_BASE, norm
    try: comp=int(payload.get('competition_id')); season=int(payload.get('season_id'))
    except Exception: raise HTTPException(400,'Укажи competition_id и season_id')
    try: games=fetch_json(f'{STATSBOMB_BASE}/matches/{comp}/{season}.json')
    except Exception as e: raise HTTPException(502,f'Список матчей StatsBomb недоступен: {e}')
    inserted=updated=skipped=0; clubs_seen=set()
    with conn() as c:
        clubs=[dict(x) for x in c.execute('SELECT id,name FROM clubs')]; by_name={x['name']:x['id'] for x in clubs}
        criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0]); tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        for g in games:
            h=(g.get('home_team') or {}).get('home_team_name',''); a=(g.get('away_team') or {}).get('away_team_name','')
            home=resolve_team(h,by_name.keys()); away=resolve_team(a,by_name.keys())
            if not home and not away: skipped+=1; continue
            mid=g.get('match_id'); date=g.get('match_date') or ''
            try: events=fetch_json(f'{STATSBOMB_BASE}/events/{mid}.json')
            except Exception: skipped+=1; continue
            xg={'home':0.0,'away':0.0}; shots={'home':0,'away':0}; big_missed={'home':0,'away':0}
            for ev in events:
                if ev.get('type',{}).get('name')!='Shot': continue
                team=(ev.get('team') or {}).get('name'); side='home' if team==h else 'away' if team==a else None
                if not side: continue
                shot=ev.get('shot') or {}; xg[side]+=float(shot.get('statsbomb_xg') or 0); shots[side]+=1
                if shot.get('shot_type',{}).get('name')=='Penalty' and shot.get('outcome',{}).get('name')!='Goal': big_missed[side]+=1
            for club,opp,side,gf,ga in [(home,away,'home',g.get('home_score'),g.get('away_score')),(away,home,'away',g.get('away_score'),g.get('home_score'))]:
                if not club or gf is None or ga is None: continue
                opp=opp or (a if side=='home' else h)
                club_id=by_name[club]; clubs_seen.add(club)
                result='W' if gf>ga else 'L' if gf<ga else 'D'
                delta=xg[side]-xg['away' if side=='home' else 'home']
                level='equal' # StatsBomb open data does not provide pre-match club strength.
                events_auto=[]
                if result=='L' and delta>1.0: events_auto.append('xg_loss')
                # Missed penalties are detected from shot events, but never inferred from generic missed shots.
                if big_missed[side]: events_auto.extend(['missed_penalty']*big_missed[side])
                tournament_name=(g.get('competition') or {}).get('competition_name','')
                tournament='Лига чемпионов' if 'Champions League' in tournament_name else 'Национальный чемпионат'
                mult=float(tournaments.get(tournament,1.0))
                class Obj: pass
                m=Obj(); m.result=result; m.opponent_level=level; m.is_home=(side=='home'); m.goals_for=int(gf); m.goals_against=int(ga); m.events=events_auto; m.big_chances_missed=0; m.tournament=tournament
                base,mult,total=calc(m,criteria,tournaments)
                stats={'xg_for':round(xg[side],3),'xg_against':round(xg['away' if side=='home' else 'home'],3),'shots':shots[side],'missed_penalties':big_missed[side]}
                ext=f'statsbomb:{mid}:{side}'
                # Enrich a matching Open-Matchday row instead of double-counting the same fixture.
                exists=c.execute('SELECT * FROM matches WHERE date=? AND club_id=? AND goals_for=? AND goals_against=? AND lower(opponent)=lower(?) ORDER BY id LIMIT 1',(date,club_id,int(gf),int(ga),opp or '')).fetchone()
                if exists and exists['data_quality']=='reviewed':
                    skipped+=1; continue
                if exists:
                    merged=json.loads(exists['stats'] or '{}'); merged.update(stats); merged['enriched_by']='StatsBomb Open Data'
                    merged_events=list(dict.fromkeys(json.loads(exists['events'] or '[]')+events_auto))
                    # Recalculate from the original match inputs with the additional xG event.
                    class Existing: pass
                    em=Existing(); em.result=exists['result']; em.opponent_level=exists['opponent_level']; em.is_home=bool(exists['is_home']); em.goals_for=exists['goals_for']; em.goals_against=exists['goals_against']; em.events=merged_events; em.big_chances_missed=exists['big_chances_missed']; em.tournament=exists['tournament']
                    eb,mm,et=calc(em,criteria,tournaments)
                    c.execute('UPDATE matches SET events=?,base_points=?,multiplier=?,total_points=?,stats=?,notes=notes || ?,data_quality=? WHERE id=?',(json.dumps(merged_events),eb,mm,et,json.dumps(merged,ensure_ascii=False),' Дополнено xG из StatsBomb Open Data.', 'fuller',exists['id']))
                    snapshot(c,exists['id'],em,criteria)
                    updated+=1
                else:
                    vals=(date,club_id,opp or 'Неизвестный соперник',result,int(gf),int(ga),level,tournament,int(side=='home'),json.dumps(events_auto),0,base,mult,total,'Автоимпорт StatsBomb Open Data. Соперник отмечен равным: источник не содержит рейтинга силы до матча.','statsbomb-open-data',ext,json.dumps(stats,ensure_ascii=False),f'https://github.com/statsbomb/open-data/tree/master/data/events/{mid}.json','xg_events')
                    prior=c.execute('SELECT id FROM matches WHERE source=? AND external_id=?',('statsbomb-open-data',ext)).fetchone()
                    if prior:
                        c.execute('UPDATE matches SET stats=?,events=?,base_points=?,multiplier=?,total_points=?,data_quality=? WHERE id=?',(vals[17],vals[9],base,mult,total,'xg_events',prior['id'])); snapshot(c,prior['id'],m,criteria); updated+=1
                    else:
                        c.execute('INSERT INTO matches(date,club_id,opponent,result,goals_for,goals_against,opponent_level,tournament,is_home,events,big_chances_missed,base_points,multiplier,total_points,notes,source,external_id,stats,source_url,data_quality) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',vals); snapshot(c,c.execute('SELECT last_insert_rowid()').fetchone()[0],m,criteria); inserted+=1
    return {'inserted':inserted,'updated':updated,'skipped':skipped,'clubs':sorted(clubs_seen),'note':'StatsBomb Open Data содержит выборочные соревнования/сезоны. xG суммирован по событиям ударов. Соперник временно считается равным, поскольку источник не предоставляет рейтинг силы до матча.'}

# AFI 0.3: preview and explicit confirmation of a single fixture.
from single_import import download, rows_csv, statsbomb_rows, enrich, canonical, date_iso, number
from uuid import uuid4
from threading import RLock
from time import monotonic
IMPORT_CACHE={}; IMPORT_LOCK=RLock()
def store_import(value):
    with IMPORT_LOCK:
        now=monotonic()
        for k in list(IMPORT_CACHE):
            if now-IMPORT_CACHE[k][0]>1800: IMPORT_CACHE.pop(k,None)
        while len(IMPORT_CACHE)>=40: IMPORT_CACHE.pop(next(iter(IMPORT_CACHE)))
        key=uuid4().hex; IMPORT_CACHE[key]=(now,value); return key

def get_import(key):
    with IMPORT_LOCK:
        v=IMPORT_CACHE.get(key)
        if not v or monotonic()-v[0]>1800: raise HTTPException(410,'Загрузите источник повторно')
        return v[1]

def import_catalog(rows,url=''):
    if not rows: raise HTTPException(400,'Завершённые матчи не найдены')
    with conn() as c: clubs=[dict(x) for x in c.execute('SELECT id,name FROM clubs')]
    names={canonical(x['name']) for x in clubs}; rows=[r for r in rows if canonical(r['home']) in names or canonical(r['away']) in names]
    if not rows: raise HTTPException(400,'Нет матчей клубов из рейтинга')
    rows.sort(key=lambda r:r['date'],reverse=True); token=store_import((rows,url))
    return {'token':token,'matches':[dict(index=i,date=r['date'],home=r['home'],away=r['away'],hg=r['hg'],ag=r['ag']) for i,r in enumerate(rows)]}

@app.post('/api/single/source')
def single_source(payload:dict):
    try:
        raw,source,url=download(str(payload.get('url','')))
        return import_catalog(statsbomb_rows(raw) if source=='statsbomb-open-data' else rows_csv(raw),url)
    except HTTPException: raise
    except ValueError as e: raise HTTPException(400,str(e))
    except Exception: raise HTTPException(502,'Источник недоступен')

@app.post('/api/single/file')
async def single_file(file:UploadFile=File(...)):
    raw=await file.read(15_000_001)
    if len(raw)>15_000_000: raise HTTPException(400,'Файл превышает 15 МБ')
    try:return import_catalog(rows_csv(raw))
    except ValueError as e:raise HTTPException(400,str(e))

def duplicate(c,m):
    return any(canonical(x['opponent'])==canonical(m.opponent) for x in c.execute('SELECT opponent FROM matches WHERE club_id=? AND date=? AND is_home=?',(m.club_id,m.date,int(m.is_home))))

def single_detail(m,criteria,tournaments):
    keys=[]
    if m.result=='L':
        keys.append({'stronger':'loss_stronger','equal':'loss_equal','weaker':'loss_weaker','underdog':'loss_underdog'}.get(m.opponent_level))
        if m.is_home:keys.append('home_loss')
        if m.goals_against-m.goals_for>=3:keys.append('heavy_loss')
    elif m.result=='D' and m.opponent_level=='underdog':keys.append('draw_underdog')
    keys+=m.events+['big_chances_missed']*m.big_chances_missed
    return [dict(name=x['name'],points=round(float(x['points'])*keys.count(x['key']),4)) for x in criteria if x.get('enabled',True) and x['key'] in keys]

@app.post('/api/single/preview')
def single_preview(payload:dict):
    rows,url=get_import(payload.get('token'))
    try:
        i=int(payload['index']); assert 0<=i<len(rows); r=enrich(dict(rows[i]))
    except (KeyError,ValueError,AssertionError,IndexError):raise HTTPException(400,'Выберите матч')
    except Exception:raise HTTPException(502,'События матча недоступны')
    result=[]
    with conn() as c:
        clubs={canonical(x['name']):dict(x) for x in c.execute('SELECT id,name FROM clubs')}; criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0]); tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        for side,other,gf,ga in [('home','away',r['hg'],r['ag']),('away','home',r['ag'],r['hg'])]:
            club=clubs.get(canonical(r[side])); opp=clubs.get(canonical(r[other])); manual=r.get('manual')
            if not club or (manual and canonical(manual['club'])!=canonical(r[side])):continue
            s=r.get(side+'_stats',{}); o=r.get(other+'_stats',{}); res='W' if gf>ga else 'L' if gf<ga else 'D'; events=[]
            if res!='W' and s.get('ht') is not None and o.get('ht') is not None and s['ht']-o['ht']>=2:events.append('blown_lead')
            if res=='L' and s.get('red'):events.append('red_card')
            if res=='L' and s.get('target')==0:events.append('zero_sot')
            if res=='L' and s.get('xg') is not None and o.get('xg') is not None and s['xg']-o['xg']>1:events.append('xg_loss')
            if s.get('missed_penalties'):events+=['missed_penalty']*s['missed_penalties']
            level=classify_opponent(r.get('delta',0)*(1 if side=='home' else -1)); tournament='Лига чемпионов' if 'Champions League' in r.get('competition','') else 'Национальный чемпионат'; missed=0
            if manual:
                level=manual.get('opponent_level') or 'equal'; tournament=manual.get('tournament') or tournament; events=[x.strip() for x in (manual.get('events') or '').split(',') if x.strip()]; missed=min(number(manual.get('big_chances_missed')) or 0,100)
            if payload.get('levels',{}).get(str(club['id'])) in ('equal','stronger','weaker','underdog'):level=payload['levels'][str(club['id'])]
            if payload.get('tournament') in tournaments:tournament=payload['tournament']
            m=MatchIn(date=r['date'],club_id=club['id'],opponent=opp['name'] if opp else r[other],result=res,goals_for=gf,goals_against=ga,is_home=side=='home',opponent_level=level,tournament=tournament,events=events,big_chances_missed=missed)
            base,mult,total=calc(m,criteria,tournaments); stats=dict(s); stats['xg_for']=s.get('xg'); stats['xg_against']=o.get('xg')
            result.append(dict(match=m.model_dump() if hasattr(m,'model_dump') else m.dict(),club=club['name'],stats=stats,opponent_stats=o,base=base,multiplier=mult,total=total,details=single_detail(m,criteria,tournaments),duplicate=duplicate(c,m)))
    token=store_import((result,r['source'],url)); return {'token':token,'entries':result}

@app.post('/api/single/commit')
def single_commit(payload:dict):
    entries,source,url=get_import(payload.get('token')); ids=payload.get('clubs',[])
    if not isinstance(ids,list) or not ids:raise HTTPException(400,'Выберите клуб')
    count=0
    with conn() as c:
        c.execute('BEGIN IMMEDIATE'); criteria=json.loads(c.execute('SELECT value FROM settings WHERE key="criteria"').fetchone()[0]); tournaments=json.loads(c.execute('SELECT value FROM settings WHERE key="tournaments"').fetchone()[0])
        for e in entries:
            m=MatchIn(**e['match'])
            if m.club_id not in ids:continue
            if not c.execute('SELECT 1 FROM clubs WHERE id=?',(m.club_id,)).fetchone():raise HTTPException(409,'Клуб удалён')
            if duplicate(c,m):raise HTTPException(409,'Матч уже существует')
            base,mult,total=calc(m,criteria,tournaments)
            if (base,mult,total)!=(e['base'],e['multiplier'],e['total']):raise HTTPException(409,'Критерии изменились. Повторите расчёт.')
            c.execute('INSERT INTO matches(date,club_id,opponent,result,goals_for,goals_against,opponent_level,tournament,is_home,events,big_chances_missed,base_points,multiplier,total_points,notes,source,stats,source_url,data_quality) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(m.date,m.club_id,m.opponent,m.result,m.goals_for,m.goals_against,m.opponent_level,m.tournament,int(m.is_home),json.dumps(m.events),m.big_chances_missed,base,mult,total,m.notes,source,json.dumps({**e['stats'],**{'opponent_'+k:v for k,v in e.get('opponent_stats',{}).items()}}),url,'reviewed')); snapshot(c,c.execute('SELECT last_insert_rowid()').fetchone()[0],m,criteria); count+=1
    if not count:raise HTTPException(400,'Выберите клуб')
    return {'imported':count}


# AWC: independent player competition; points stored as integer hundredths.
from datetime import date as calendar_date
from decimal import Decimal, ROUND_HALF_UP

class AWCPlayerIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    club: str = Field(min_length=1, max_length=100)

class AWCPerformanceIn(BaseModel):
    player_id: int
    date: calendar_date
    opponent: str = Field(default='', max_length=100)
    tournament: str = Field(default='', max_length=100)
    description: str = Field(min_length=1, max_length=500)
    points: Decimal = Field(ge=-10000, le=10000, max_digits=7, decimal_places=2)

def awc_text(value):
    value = value.strip()
    if not value: raise HTTPException(422, 'Заполните обязательные поля')
    return value

@app.get('/api/awc')
def awc_public():
    with conn() as c:
        players = [dict(r) for r in c.execute("""SELECT p.id,p.name,p.club,COALESCE(SUM(a.points),0) AS points,COUNT(a.id) AS performances FROM awc_players p LEFT JOIN awc_performances a ON a.player_id=p.id AND a.is_void=0 GROUP BY p.id ORDER BY points DESC,p.name COLLATE NOCASE,p.id""")]
        entries = [dict(r) for r in c.execute("""SELECT a.id,a.player_id,a.date,a.opponent,a.tournament,a.description,a.points,p.name,p.club FROM awc_performances a JOIN awc_players p ON p.id=a.player_id WHERE a.is_void=0 ORDER BY a.date DESC,a.id DESC""")]
    for i,p in enumerate(players):
        p['rank']=i+1; p['points']/=100
    for a in entries: a['points']/=100
    return {'players':players,'performances':entries}

@app.get('/api/awc/admin')
def awc_admin():
    data=awc_public()
    with conn() as c:
        data['journal']=[dict(r) for r in c.execute("SELECT a.*,p.name,p.club FROM awc_performances a JOIN awc_players p ON p.id=a.player_id ORDER BY a.date DESC,a.id DESC")]
    for a in data['journal']: a['points']/=100
    return data

@app.post('/api/awc/players', status_code=201)
def awc_add_player(payload: AWCPlayerIn):
    name,club=awc_text(payload.name),awc_text(payload.club)
    try:
        with conn() as c:
            if any(r['name'].casefold()==name.casefold() and r['club'].casefold()==club.casefold() for r in c.execute('SELECT name,club FROM awc_players')):
                raise HTTPException(409,'Игрок уже существует')
            cur=c.execute('INSERT INTO awc_players(name,club) VALUES (?,?)',(name,club))
            return {'id':cur.lastrowid}
    except sqlite3.IntegrityError: raise HTTPException(409,'Игрок уже существует')

@app.put('/api/awc/players/{player_id}')
def awc_edit_player(player_id: int, payload: AWCPlayerIn):
    name,club=awc_text(payload.name),awc_text(payload.club)
    try:
        with conn() as c:
            if any(r['name'].casefold()==name.casefold() and r['club'].casefold()==club.casefold() for r in c.execute('SELECT name,club FROM awc_players WHERE id!=?',(player_id,))):
                raise HTTPException(409,'Игрок уже существует')
            if not c.execute('UPDATE awc_players SET name=?,club=? WHERE id=?',(name,club,player_id)).rowcount: raise HTTPException(404,'Игрок не найден')
    except sqlite3.IntegrityError: raise HTTPException(409,'Игрок уже существует')
    return {'ok':True}

@app.delete('/api/awc/players/{player_id}')
def awc_remove_player(player_id: int):
    with conn() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM awc_performances WHERE player_id=?',(player_id,)).fetchone(): raise HTTPException(409,'У игрока есть история выступлений')
        if not c.execute('DELETE FROM awc_players WHERE id=?',(player_id,)).rowcount: raise HTTPException(404,'Игрок не найден')
    return {'ok':True}

@app.post('/api/awc/performances',status_code=201)
def awc_add_performance(payload: AWCPerformanceIn):
    description=awc_text(payload.description)
    points=int((payload.points*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    if not points: raise HTTPException(422,'Укажите ненулевое количество баллов')
    with conn() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM awc_players WHERE id=?',(payload.player_id,)).fetchone(): raise HTTPException(404,'Игрок не найден')
        cur=c.execute('INSERT INTO awc_performances(player_id,date,opponent,tournament,description,points) VALUES (?,?,?,?,?,?)',(payload.player_id,payload.date.isoformat(),payload.opponent.strip(),payload.tournament.strip(),description,points))
        return {'id':cur.lastrowid}

class AWCVisibilityIn(BaseModel):
    void: bool

@app.put('/api/awc/performances/{entry_id}')
def awc_void_performance(entry_id: int,payload: AWCVisibilityIn):
    with conn() as c:
        if not c.execute('UPDATE awc_performances SET is_void=? WHERE id=?',(int(payload.void),entry_id)).rowcount: raise HTTPException(404,'Запись не найдена')
    return {'ok':True}
