"""Free-source collectors for AFI v0.2. No API keys; polite, on-demand requests only."""
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
import csv, io, json, re, unicodedata
from datetime import datetime
from difflib import SequenceMatcher

OPEN_MATCHDAY = 'https://raw.githubusercontent.com/oladeeayo/open-matchday/master'
UA = 'AFI-Anomaly-Football-Index/0.2 (personal football analytics; contact: local-user)'
LEAGUES = [
 {'code':'ENG_1_premier-league','name':'Англия — Премьер-лига','country':'ENG'},
 {'code':'ESP_1_la-liga','name':'Испания — Ла Лига','country':'ESP'},
 {'code':'ITA_1_serie-a','name':'Италия — Серия A','country':'ITA'},
 {'code':'GER_1_bundesliga','name':'Германия — Бундеслига','country':'GER'},
 {'code':'FRA_1_ligue-1','name':'Франция — Лига 1','country':'FRA'},
 {'code':'NED_1_eredivisie','name':'Нидерланды — Эредивизи','country':'NED'},
 {'code':'POR_1_primeira-liga','name':'Португалия — Примейра','country':'POR'},
 {'code':'BEL_1_pro-league','name':'Бельгия — Про-лига','country':'BEL'},
 {'code':'TUR_1_super-lig','name':'Турция — Суперлига','country':'TUR'},
 {'code':'GRE_1_super-league','name':'Греция — Суперлига','country':'GRE'},
 {'code':'UEFA_1_champions-league','name':'УЕФА — Лига чемпионов','country':'UEFA'},
 {'code':'UEFA_2_europa-league','name':'УЕФА — Лига Европы','country':'UEFA'},
 {'code':'UEFA_3_conference-league','name':'УЕФА — Лига конференций','country':'UEFA'},
 {'code':'ENG_2_championship','name':'Англия — Чемпионшип','country':'ENG'},
]
ALIASES = {
 'manchester united':'Манчестер Юнайтед','man utd':'Манчестер Юнайтед','man united':'Манчестер Юнайтед',
 'manchester city':'Манчестер Сити','man city':'Манчестер Сити','atletico madrid':'Атлетико Мадрид','atletico':'Атлетико Мадрид',
 'juventus':'Ювентус','borussia dortmund':'Боруссия Дортмунд','dortmund':'Боруссия Дортмунд','psg':'ПСЖ','paris saint germain':'ПСЖ',
 'barcelona':'Барселона','barca':'Барселона','milan':'Милан','ac milan':'Милан','bayern munich':'Бавария Мюнхен','bayern munchen':'Бавария Мюнхен',
 'arsenal':'Арсенал','real madrid':'Реал Мадрид','inter':'Интер Милан','inter milan':'Интер Милан','chelsea':'Челси','napoli':'Наполи',
 'liverpool':'Ливерпуль','tottenham':'Тоттенхэм Хотспур','tottenham hotspur':'Тоттенхэм Хотспур','roma':'Рома'
}
def norm(s):
 s=unicodedata.normalize('NFKD',str(s or '')).encode('ascii','ignore').decode().lower()
 return re.sub(r'[^a-z0-9]+',' ',s).strip()
def fetch(url, timeout=25):
 req=Request(url,headers={'User-Agent':UA,'Accept':'text/csv,application/json,text/plain,*/*'})
 with urlopen(req,timeout=timeout) as r: return r.read()
def parse_csv(raw):
 text=raw.decode('utf-8-sig',errors='replace')
 return list(csv.DictReader(io.StringIO(text)))
def season_codes():
 # Current season and previous three; user can also request older codes.
 y=datetime.now().year
 if datetime.now().month < 7: start=y-1
 else: start=y
 return [f'{(start-i)%100:02d}{(start-i+1)%100:02d}' for i in range(4)]
def resolve_team(name, club_names):
 n=norm(name)
 if n in ALIASES:
  candidate=ALIASES[n]
  return candidate if candidate in club_names else None
 exact={norm(x):x for x in club_names}
 if n in exact:return exact[n]
 # Conservative fuzzy match only for very close spellings; never create a new club silently.
 scores=sorted(((SequenceMatcher(None,n,norm(x)).ratio(),x) for x in club_names),reverse=True)
 if scores and scores[0][0]>=0.94 and (len(scores)==1 or scores[0][0]-scores[1][0]>=0.04): return scores[0][1]
 return None

def fetch_open_matchday(league, season):
 url=f'{OPEN_MATCHDAY}/data/{league}/results_{season}.csv'
 raw=fetch(url)
 return parse_csv(raw),url

def classify_opponent(delta):
 # Delta = tracked club's pre-match Elo minus opponent's pre-match Elo.
 if delta <= -100:return 'stronger'
 if delta <= 100:return 'equal'
 if delta <= 250:return 'weaker'
 return 'underdog'

def auto_level_history(rows):
 """Build simple transparent Elo ratings from chronological match results."""
 ratings={}; ordered=sorted(rows,key=lambda r:(r.get('date') or '',r.get('home') or ''))
 for r in ordered:
  h,a=r.get('home',''),r.get('away','')
  if not h or not a: continue
  rh,ra=ratings.get(norm(h),1500.0),ratings.get(norm(a),1500.0)
  r['_elo_home'],r['_elo_away']=rh,ra
  try: hg,ag=int(r.get('ft_home') or 0),int(r.get('ft_away') or 0)
  except ValueError: continue
  actual=1 if hg>ag else 0 if hg<ag else .5
  expected=1/(1+10**((ra-rh)/400))
  # K=24, simple Elo update. Draws count as 0.5.
  change=24*(actual-expected)
  ratings[norm(h)]=rh+change; ratings[norm(a)]=ra-change
 return ordered

def stats_for_side(row, side):
 other='away' if side=='home' else 'home'
 keys=['shots','target','fouls','yellow','red','corners']
 return {k: _int_or_none(row.get(f'{side}_{k}')) for k in keys} | {f'opponent_{k}':_int_or_none(row.get(f'{other}_{k}')) for k in keys}
def _int_or_none(v):
 try:return int(v) if v not in (None,'') else None
 except (ValueError,TypeError):return None

STATSBOMB_BASE='https://raw.githubusercontent.com/statsbomb/open-data/master/data'
def fetch_json(url):
 return json.loads(fetch(url,timeout=35).decode('utf-8'))
