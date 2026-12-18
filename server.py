"""Hetty's Hideout dashboard helper.

Serves the dashboard page and one JSON endpoint (/api/state) that combines:
  - hardware sensors from LibreHardwareMonitor's web server (http://localhost:8085/data.json)
  - what's playing in Windows (Spotify, YouTube, etc.) via the Windows media controls
  - weather from Open-Meteo (no key needed)
  - Sleeper fantasy matchups + ESPN's public NFL scoreboard for game clocks

Run with: python server.py         (or pythonw server.py to hide the console)
Diagnostics: python server.py --test
"""
import json, os, sys, time, threading, hashlib, traceback, logging, re
import urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
logging.basicConfig(filename=os.path.join(HERE, 'dashboard.log'), level=logging.INFO,
                    format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('dash')

CONFIG_PATH = os.path.join(HERE, 'config.json')
DEFAULTS = {
    "port": 8787,
    "allow_phone": False,              # True = other devices on your Wi-Fi can open /control
    "sleeper_username": "",              # your Sleeper username (set it in config.json)
    "weather": {"place": "Brookville, PA", "lat": 41.1612, "lon": -79.0831},
    "lhm_url": "http://localhost:8085/data.json",
    "league_names": {},                # optional: {"league_id": "Short name"}
    "auto_rotate_leagues": False,
    "rotate_seconds": 45,
    "current_league": None,
    "idle_screen": {"enabled": True, "after_minutes": 5, "max_hours": 2}
}


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        save_config(cfg)
    except Exception:
        log.exception('config.json unreadable, using defaults')
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


CFG = load_config()
STATE = {"cpu": None, "gpu": None, "ram": None, "fps": None, "media": None, "weather": None, "fantasy": None, "matchups": []}
ART = {"bytes": None, "type": "image/jpeg"}
LOCK = threading.Lock()
UA = {'User-Agent': 'HettysHideoutDashboard/1.0'}


def get_json(url, timeout=8):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def every(seconds, fn, name):
    def loop():
        while True:
            try:
                fn()
            except Exception as e:
                log.warning('%s failed: %s', name, e)
            time.sleep(seconds() if callable(seconds) else seconds)
    threading.Thread(target=loop, name=name, daemon=True).start()


# ------------------------------------------------------------------ hardware (LibreHardwareMonitor)
def num(v):
    if v is None:
        return None
    t = str(v)
    t = t.replace(',', '') if ('.' in t and ',' in t) else t.replace(',', '.')
    m = re.search(r'-?\d+(?:\.\d+)?', t)
    return float(m.group(0)) if m else None


def walk(node, out, hw=None):
    sid = node.get('SensorId') or ''
    if sid:
        parts = sid.strip('/').split('/')
        out.append({'hw': parts[0] if parts else '', 'type': node.get('Type') or (parts[-2] if len(parts) > 2 else ''),
                    'text': node.get('Text', ''), 'value': num(node.get('Value')), 'raw': node.get('Value'), 'sid': sid})
    for c in node.get('Children', []) or []:
        walk(c, out, hw)


def pick(sensors, hw_prefixes, typ, names):
    cands = [s for s in sensors if any(s['hw'].startswith(p) for p in hw_prefixes) and s['type'].lower() == typ.lower()
             and s['value'] is not None]
    for n in names:
        for s in cands:
            if s['text'].lower() == n.lower():
                return s['value']
    for n in names:
        for s in cands:
            if n.lower() in s['text'].lower():
                return s['value']
    return None


CPU_HW = ('amdcpu', 'intelcpu', 'cpu')
GPU_HW = ('gpu-nvidia', 'nvidiagpu', 'gpu-amd', 'atigpu', 'gpu-intel', 'intelgpu', 'gpu')


def read_hardware():
    data = get_json(CFG['lhm_url'], timeout=3)
    sensors = []
    walk(data, sensors)
    # discrete GPU first: prefer nvidia/amd over intel integrated
    gpu_hw = [p for p in ('gpu-nvidia', 'nvidiagpu', 'gpu-amd', 'atigpu') if any(s['hw'].startswith(p) for s in sensors)] or list(GPU_HW)
    cpu_clocks = [s['value'] for s in sensors if s['hw'].startswith(CPU_HW) and s['type'].lower() == 'clock'
                  and re.fullmatch(r'(core|cpu core) #\d+', s['text'].lower()) and s['value']]
    cpu = {
        'temp': pick(sensors, CPU_HW, 'temperature', ['Core (Tctl/Tdie)', 'CPU Package', 'Core (Tctl)', 'Core (Tdie)', 'Package', 'Core Max', 'Tctl']),
        'load': pick(sensors, CPU_HW, 'load', ['CPU Total', 'Total']),
        'clock': ((pick(sensors, CPU_HW, 'clock', ['Cores (Average)']) or (sum(cpu_clocks) / len(cpu_clocks) if cpu_clocks else 0)) / 1000) or None,
        'power': pick(sensors, CPU_HW, 'power', ['Package', 'CPU Package', 'Core (SVI2 TFN)']),
    }
    vram = pick(sensors, gpu_hw, 'smalldata', ['GPU Memory Used', 'D3D Dedicated Memory Used', 'Memory Used'])
    gclk = pick(sensors, gpu_hw, 'clock', ['GPU Core', 'Core'])
    gpu = {
        'temp': pick(sensors, gpu_hw, 'temperature', ['GPU Core', 'Core', 'GPU Hot Spot']),
        'load': pick(sensors, gpu_hw, 'load', ['GPU Core', 'Core', 'D3D 3D']),
        'clock': gclk / 1000 if gclk else None,
        'power': pick(sensors, gpu_hw, 'power', ['GPU Package', 'GPU Power', 'Package', 'GPU Board Power']),
        'vram': vram / 1024 if vram else None,
    }
    used = pick(sensors, ('ram', 'memory'), 'data', ['Memory Used', 'Used Memory'])
    avail = pick(sensors, ('ram', 'memory'), 'data', ['Memory Available', 'Available Memory'])
    ram = {'used': used, 'total': (used + avail) if used is not None and avail is not None else None}
    with LOCK:
        STATE.update(cpu=cpu, gpu=gpu, ram=ram)
    return sensors


def hardware_loop():
    try:
        read_hardware()
    except Exception:
        with LOCK:
            STATE.update(cpu=None, gpu=None, ram=None)
        raise


# ------------------------------------------------------------------ now playing (Windows media controls)
MEDIA_OK = True
try:
    import asyncio
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager
    from winrt.windows.storage.streams import Buffer, InputStreamOptions, DataReader
except Exception as e:  # not on Windows, or packages missing
    MEDIA_OK = False
    MEDIA_ERR = str(e)


async def _media():
    mgr = await MediaManager.request_async()
    s = mgr.get_current_session()
    if s is None:
        return None
    props = await s.try_get_media_properties_async()
    info = s.get_playback_info()
    playing = int(info.playback_status) == 4
    tl = s.get_timeline_properties()

    def secs(v):
        return v.total_seconds() if hasattr(v, 'total_seconds') else (v / 1e7 if isinstance(v, (int, float)) else 0)
    pos, end = secs(tl.position), secs(tl.end_time)
    try:  # players only report position on change; advance it ourselves while playing
        upd = tl.last_updated_time
        if playing and upd and upd.year > 2000:
            pos += max(0, (datetime.now(timezone.utc) - upd.astimezone(timezone.utc)).total_seconds())
    except Exception:
        pass
    art_key = None
    if props.thumbnail is not None:
        key = f'{props.title}|{props.artist}'
        art_key = hashlib.md5(key.encode()).hexdigest()[:10]
        if ART.get('key') != art_key:
          try:
            stream = await props.thumbnail.open_read_async()
            buf = Buffer(stream.size)
            await stream.read_async(buf, buf.capacity, InputStreamOptions.READ_AHEAD)
            data = bytearray(buf.length)
            DataReader.from_buffer(buf).read_bytes(data)
            ART.update(bytes=bytes(data), key=art_key,
                       type='image/png' if bytes(data[:4]) == b'\x89PNG' else 'image/jpeg')
          except Exception as e:
            log.info('album art unavailable: %s', e)
            ART.update(bytes=None, key=art_key)
    return {'title': props.title, 'artist': props.artist, 'playing': playing,
            'position': min(pos, end) if end else pos, 'duration': end or None,
            'art': f'/api/art?{art_key}' if art_key and ART.get('bytes') else None}


def media_loop():
    if not MEDIA_OK:
        return
    m = asyncio.run(_media())
    if m and not m['title']:
        m = None
    with LOCK:
        STATE['media'] = m


# ------------------------------------------------------------------ weather (Open-Meteo)
WMO = {0: ('Clear', 'clear'), 1: ('Mostly clear', 'clear'), 2: ('Partly cloudy', 'cloud'), 3: ('Cloudy', 'cloud'),
       45: ('Fog', 'cloud'), 48: ('Fog', 'cloud'), 51: ('Drizzle', 'rain'), 53: ('Drizzle', 'rain'), 55: ('Drizzle', 'rain'),
       61: ('Light rain', 'rain'), 63: ('Rain', 'rain'), 65: ('Heavy rain', 'rain'), 66: ('Freezing rain', 'rain'),
       67: ('Freezing rain', 'rain'), 71: ('Light snow', 'snow'), 73: ('Snow', 'snow'), 75: ('Heavy snow', 'snow'),
       77: ('Snow grains', 'snow'), 80: ('Showers', 'rain'), 81: ('Showers', 'rain'), 82: ('Heavy showers', 'rain'),
       85: ('Snow showers', 'snow'), 86: ('Snow showers', 'snow'), 95: ('Thunderstorms', 'storm'),
       96: ('Thunderstorms', 'storm'), 99: ('Thunderstorms', 'storm')}


def weather_loop():
    w = CFG['weather']
    q = urllib.parse.urlencode({'latitude': w['lat'], 'longitude': w['lon'], 'current': 'temperature_2m,weather_code,is_day',
                                'daily': 'temperature_2m_max,temperature_2m_min', 'temperature_unit': 'fahrenheit',
                                'timezone': 'auto', 'forecast_days': 1})
    d = get_json('https://api.open-meteo.com/v1/forecast?' + q)
    code = d['current']['weather_code']
    summary, icon = WMO.get(code, ('', 'cloud'))
    if icon == 'clear' and not d['current'].get('is_day', 1):
        icon = 'night'
    with LOCK:
        STATE['weather'] = {'temp': d['current']['temperature_2m'], 'summary': summary, 'icon': icon,
                            'hi': d['daily']['temperature_2m_max'][0], 'lo': d['daily']['temperature_2m_min'][0],
                            'place': w['place']}


# ------------------------------------------------------------------ NFL game status (ESPN public scoreboard)
GAMES = {}  # team abbr -> {opp, state, status}
ESPN_FIX = {'WSH': 'WAS', 'JAC': 'JAX', 'LA': 'LAR'}


def game_status(e):
    st = e['status']['type']
    if st['state'] == 'pre':
        t = datetime.fromisoformat(e['date'].replace('Z', '+00:00')).astimezone()
        h = t.strftime('%I:%M %p').lstrip('0').lower()
        return t.strftime('%a ') + h
    if st['state'] == 'post':
        return 'Final' if 'OT' not in st.get('shortDetail', '') else 'Final OT'
    if 'half' in st.get('shortDetail', '').lower():
        return 'Half'
    per = e['status'].get('period', 0)
    q = f'Q{per}' if per <= 4 else 'OT'
    return f"{q} {e['status'].get('displayClock', '')}".strip()


def scoreboard_loop():
    d = get_json('https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard')
    games = {}
    for e in d.get('events', []):
        comps = e['competitions'][0]['competitors']
        teams = {c['homeAway']: ESPN_FIX.get(c['team']['abbreviation'], c['team']['abbreviation']) for c in comps}
        st = e['status']['type']['state']
        text = game_status(e)
        for side, other, word in (('home', 'away', 'vs'), ('away', 'home', '@')):
            games[teams[side]] = {'opp': f"{word} {teams[other]}", 'state': st, 'status': text}
    GAMES.clear()
    GAMES.update(games)


def any_live():
    return any(g['state'] == 'in' for g in GAMES.values())


# ------------------------------------------------------------------ Sleeper
SLP = 'https://api.sleeper.app/v1/'
SL = {'user_id': None, 'season': None, 'week': None, 'leagues': [], 'meta': {}, 'players': {}, 'players_day': None}
PLAYERS_PATH = os.path.join(HERE, 'players_cache.json')


def load_players():
    today = datetime.now().strftime('%Y-%m-%d')
    if SL['players_day'] == today:
        return
    try:
        st = os.stat(PLAYERS_PATH)
        fresh = datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d') == today
    except FileNotFoundError:
        fresh = False
    if not fresh:
        raw = get_json(SLP + 'players/nfl', timeout=60)
        slim = {pid: {'n': (f"{p.get('first_name', '')} {p.get('last_name', '')}").strip(), 'p': p.get('position'),
                      't': p.get('team')} for pid, p in raw.items()}
        with open(PLAYERS_PATH, 'w', encoding='utf-8') as f:
            json.dump(slim, f)
    with open(PLAYERS_PATH, encoding='utf-8') as f:
        SL['players'] = json.load(f)
    SL['players_day'] = today


def sleeper_setup():
    """Leagues, rosters, owners: refreshed every 10 minutes."""
    user = get_json(SLP + 'user/' + urllib.parse.quote(CFG['sleeper_username']))
    state = get_json(SLP + 'state/nfl')
    SL['user_id'], SL['season'], SL['week'] = user['user_id'], state['season'], max(1, int(state.get('display_week') or state.get('week') or 1))
    leagues = get_json(f"{SLP}user/{SL['user_id']}/leagues/nfl/{SL['season']}")
    seen, out = {}, []
    for l in leagues:
        nm = CFG['league_names'].get(l['league_id']) or l['name']
        seen[nm] = seen.get(nm, 0) + 1
        out.append({'id': l['league_id'], 'name': nm if seen[nm] == 1 else f"{nm} {seen[nm]}",
                    'slots': [p for p in l.get('roster_positions', []) if p not in ('BN', 'TAXI', 'IR')]})
    load_players()                     # names first, so the lineup never shows bare IDs
    metas = {}
    for l in out:
        rosters = get_json(f"{SLP}league/{l['id']}/rosters")
        users = get_json(f"{SLP}league/{l['id']}/users")
        uname = {u['user_id']: (u.get('metadata') or {}).get('team_name') or u.get('display_name') for u in users}
        owner_of = {r['roster_id']: uname.get(r.get('owner_id'), 'Team ' + str(r['roster_id'])) for r in rosters}
        mine = next((r['roster_id'] for r in rosters if r.get('owner_id') == SL['user_id']
                     or SL['user_id'] in (r.get('co_owners') or [])), None)
        metas[l['id']] = {'mine': mine, 'owner_of': owner_of}
    SL['meta'].update(metas)
    SL['leagues'] = out
    if not CFG.get('current_league') or CFG['current_league'] not in [l['id'] for l in out]:
        CFG['current_league'] = out[0]['id'] if out else None
    _safe(fantasy_loop)                # show the lineup right away


def player_line(pid, slot, pts):
    if not pid or pid == '0':
        return {'slot': slot, 'name': 'Empty', 'team': '', 'opp': '', 'status': '', 'live': False, 'started': False, 'pts': None}
    p = SL['players'].get(pid, {})
    team = p.get('t') or (pid if pid.isalpha() else '')
    name = p.get('n') or pid
    if p.get('p') == 'DEF' or pid.isalpha():
        name = (p.get('n', '').split(' ')[-1] if p.get('n') else pid) + ' D/ST'
    g = GAMES.get(team)
    if g is None:
        return {'slot': slot, 'name': name, 'team': team, 'opp': '', 'status': 'Bye' if team else '', 'live': False,
                'started': pts not in (None, 0), 'pts': pts}
    return {'slot': slot, 'name': name, 'team': team, 'opp': g['opp'], 'status': g['status'], 'live': g['state'] == 'in',
            'started': g['state'] != 'pre', 'pts': pts}


def fantasy_loop():
    if not SL['leagues']:
        return
    if CFG.get('auto_rotate_leagues'):
        ids = [l['id'] for l in SL['leagues']]
        CFG['current_league'] = ids[int(time.time() // CFG['rotate_seconds']) % len(ids)]
    lid = CFG['current_league']
    lg = next(l for l in SL['leagues'] if l['id'] == lid)
    meta = SL['meta'][lid]
    matchups = get_json(f"{SLP}league/{lid}/matchups/{SL['week']}")
    me = next((m for m in matchups if m['roster_id'] == meta['mine']), None)
    opp = next((m for m in matchups if me and m.get('matchup_id') == me.get('matchup_id') and m['roster_id'] != me['roster_id']), None) \
        if me and me.get('matchup_id') else None
    starters = []
    if me:
        for i, pid in enumerate(me.get('starters') or []):
            pts = (me.get('starters_points') or [None] * 99)[i] if i < len(me.get('starters_points') or []) else None
            starters.append(player_line(pid, lg['slots'][i] if i < len(lg['slots']) else 'FLEX', pts))
    with LOCK:
        STATE['fantasy'] = {
            'leagues': [{'id': l['id'], 'name': l['name']} for l in SL['leagues']], 'current': lid, 'week': SL['week'],
            'me': {'name': meta['owner_of'].get(meta['mine'], 'You'), 'points': me.get('points') if me else None},
            'opp': {'name': meta['owner_of'].get(opp['roster_id'], 'Opponent'), 'points': opp.get('points')} if opp else None,
            'starters': starters}


def set_league(lid):
    if any(l['id'] == lid for l in SL['leagues']):
        CFG['current_league'] = lid
        save_config(CFG)
        threading.Thread(target=lambda: _safe(fantasy_loop), daemon=True).start()
        return True
    return False


def _safe(fn):
    try:
        fn()
    except Exception as e:
        log.warning('%s: %s', fn.__name__, e)


def all_matchups_loop():
    """Score of every league this week, for the idle screen."""
    if not SL['leagues']:
        return
    out = []
    for lg in SL['leagues']:
        meta = SL['meta'].get(lg['id'])
        if not meta:
            continue
        ms = get_json(f"{SLP}league/{lg['id']}/matchups/{SL['week']}")
        me = next((m for m in ms if m['roster_id'] == meta['mine']), None)
        opp = next((m for m in ms if me and me.get('matchup_id') and m.get('matchup_id') == me.get('matchup_id')
                    and m['roster_id'] != me['roster_id']), None)
        live = False
        for pid in (me or {}).get('starters') or []:
            team = (SL['players'].get(pid) or {}).get('t') or (pid if pid.isalpha() else None)
            if team and GAMES.get(team, {}).get('state') == 'in':
                live = True
                break
        out.append({'id': lg['id'], 'name': lg['name'], 'week': SL['week'], 'live': live,
                    'me': me.get('points') if me else None, 'opp': opp.get('points') if opp else None,
                    'oppName': meta['owner_of'].get(opp['roster_id']) if opp else None})
    with LOCK:
        STATE['matchups'] = out


# ------------------------------------------------------------------ idle screen (both main monitors)
IDLE = {'procs': [], 'since': None, 'grace_until': 0, 'count': 0, 'checked': 0, 'done': False}
WIN = sys.platform == 'win32'
if WIN:
    import ctypes, subprocess
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]

    def idle_seconds():
        li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(li)
        user32.GetLastInputInfo(ctypes.byref(li))
        return ((kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0

    def monitors():
        found = []
        CB = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def cb(h, hdc, rc, lp):
            mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(mi)
            user32.GetMonitorInfoW(h, ctypes.byref(mi))
            r = mi.rcMonitor
            found.append({'x': r.left, 'y': r.top, 'w': r.right - r.left, 'h': r.bottom - r.top, 'primary': bool(mi.dwFlags & 1)})
            return 1
        user32.EnumDisplayMonitors(None, None, CB(cb), 0)
        # leave the 8.8" screen alone (it's about 4:1)
        return [m for m in found if m['h'] and not (3.3 < m['w'] / m['h'] < 4.7 or 3.3 < m['h'] / m['w'] < 4.7)]

    def fullscreen_app():
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        cls = ctypes.create_unicode_buffer(64); user32.GetClassNameW(hwnd, cls, 64)
        if cls.value in ('Progman', 'WorkerW', 'Shell_TrayWnd'):
            return False
        r = wintypes.RECT(); user32.GetWindowRect(hwnd, ctypes.byref(r))
        mi = MONITORINFO(); mi.cbSize = ctypes.sizeof(mi)
        user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
        m = mi.rcMonitor
        return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom

    def keep_awake(on):
        ES_CONTINUOUS, ES_SYSTEM, ES_DISPLAY = 0x80000000, 0x1, 0x2
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ((ES_SYSTEM | ES_DISPLAY) if on else 0))

    _u32 = ctypes.WinDLL('user32')          # private copy so these signatures don't affect the calls above
    _u32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p), ctypes.c_void_p]
    _u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
    _u32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    _u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    _u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]

    def raise_idle_windows():
        """Pin the idle-screen windows above everything (Windows won't let them take focus from an app you're using)."""
        found = []
        CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, lp):
            if _u32.IsWindowVisible(hwnd):
                n = _u32.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    _u32.GetWindowTextW(hwnd, buf, n + 1)
                    if "Hetty's Hideout idle" in buf.value:
                        found.append(hwnd)
            return True
        _u32.EnumWindows(CB(cb), None)
        for h in found:   # HWND_TOPMOST; NOSIZE | NOMOVE | NOACTIVATE | SHOWWINDOW
            _u32.SetWindowPos(h, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
        return len(found)

    def raise_for_a_while(seconds=15):
        end = time.time() + seconds
        while time.time() < end and IDLE['procs']:
            try:
                raise_idle_windows()
            except Exception as e:
                log.warning('raise idle windows failed: %s', e)
                return
            time.sleep(0.5)

    def edge_path():
        for base in (os.environ.get('ProgramFiles(x86)', ''), os.environ.get('ProgramFiles', '')):
            p = os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe')
            if os.path.exists(p):
                return p
        return None


def idle_show(grace=0):
    if not WIN or IDLE['procs']:
        return
    mons = monitors()
    edge = edge_path()
    if not mons or not edge:
        return
    gx0 = min(m['x'] for m in mons)
    gw = max(m['x'] + m['w'] for m in mons) - gx0
    base = f"http://127.0.0.1:{CFG['port']}/ambient.html"
    for i, m in enumerate(sorted(mons, key=lambda m: m['x'])):
        role = 'solo' if len(mons) == 1 else ('main' if m['primary'] else 'side')
        url = f"{base}?role={role}&gx={m['x'] - gx0}&gw={gw}"
        prof = os.path.join(os.environ.get('LOCALAPPDATA', HERE), 'HettysHideout', f'ambient{i}')
        IDLE['procs'].append(subprocess.Popen([edge, '--kiosk', url, '--edge-kiosk-type=fullscreen', '--no-first-run',
                                               f'--user-data-dir={prof}', f"--window-position={m['x']},{m['y']}",
                                               f"--window-size={m['w']},{m['h']}"]))
    IDLE['since'] = time.time()
    IDLE['grace_until'] = time.time() + grace
    IDLE['count'] = len(mons)
    IDLE['checked'] = time.time()
    threading.Thread(target=raise_for_a_while, daemon=True).start()   # Edge needs a moment to create its windows
    log.info('idle screen on (%d monitors: %s)', len(mons), ', '.join(f"{m['w']}x{m['h']}@{m['x']},{m['y']}" for m in mons))


def idle_hide():
    if not IDLE['procs']:
        return
    for pr in IDLE['procs']:
        try:
            pr.kill()
        except Exception:
            pass
    IDLE['procs'] = []
    IDLE['since'] = None
    try:  # Edge sometimes hands the window to a child process; close any leftovers
        subprocess.run(['powershell', '-NoProfile', '-Command',
                        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*HettysHideout\\ambient*' } | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], creationflags=0x08000000, timeout=10)
    except Exception:
        pass
    log.info('idle screen off')


def idle_loop():
    if not WIN:
        return
    cfg = CFG.get('idle_screen') or {}
    idle = idle_seconds()
    if idle < 1.5:
        IDLE['done'] = False                 # you're back: the next idle period can show it again
    if IDLE['procs']:
        back = idle < 1.5 and time.time() > IDLE['grace_until']
        too_long = time.time() - IDLE['since'] > float(cfg.get('max_hours', 2)) * 3600
        if back or too_long:
            idle_hide()
            if too_long and not back:
                IDLE['done'] = True          # stay closed until you return, so the screens can sleep
        elif time.time() - IDLE['checked'] > 5:
            IDLE['checked'] = time.time()
            try:
                raise_idle_windows()             # stay on top if another app jumped in front
            except Exception:
                pass
            n = len(monitors())              # a monitor woke up or dropped out: redraw on the current set
            if n and n != IDLE['count']:
                log.info('monitor count changed (%d -> %d), redrawing idle screen', IDLE['count'], n)
                since = IDLE['since']
                idle_hide()
                idle_show()
                if IDLE['procs']:
                    IDLE['since'] = since    # keep the original 2-hour clock
    elif (cfg.get('enabled', True) and not IDLE['done'] and idle >= float(cfg.get('after_minutes', 5)) * 60
          and not fullscreen_app()):
        idle_show()
    awake = bool(IDLE['procs'])          # this loop's thread owns the keep-screens-on request
    if IDLE.get('awake') != awake:
        keep_awake(awake)
        IDLE['awake'] = awake


# ------------------------------------------------------------------ web server
class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == '/api/state':
            with LOCK:
                out = dict(STATE)
            try:
                out['v'] = int(os.path.getmtime(os.path.join(HERE, 'index.html')))
            except OSError:
                pass
            return self._json(out)
        if u.path == '/api/art':
            if not ART['bytes']:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', ART['type'])
            self.send_header('Cache-Control', 'max-age=3600')
            self.end_headers()
            self.wfile.write(ART['bytes'])
            return
        if u.path == '/api/settings':
            return self._json({'auto_rotate': CFG.get('auto_rotate_leagues'), 'rotate_seconds': CFG.get('rotate_seconds')})
        if u.path in ('/', ''):
            self.path = '/index.html'
        if u.path == '/control':
            self.path = '/control.html'
        return super().do_GET()

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == '/api/league':
            CFG['auto_rotate_leagues'] = False
            return self._json({'ok': set_league((q.get('id') or [''])[0])})
        if u.path == '/api/idle/preview':
            threading.Thread(target=lambda: idle_show(grace=4), daemon=True).start()
            return self._json({'ok': True})
        if u.path == '/api/rotate':
            CFG['auto_rotate_leagues'] = (q.get('on') or ['0'])[0] == '1'
            save_config(CFG)
            return self._json({'ok': True, 'auto_rotate': CFG['auto_rotate_leagues']})
        self.send_error(404)


def start_workers():
    every(1, hardware_loop, 'hardware')
    every(1, media_loop, 'media')
    every(900, weather_loop, 'weather')
    every(lambda: 20 if any_live() else 300, scoreboard_loop, 'scoreboard')
    every(600, sleeper_setup, 'sleeper-setup')
    time.sleep(2)
    every(lambda: 15 if any_live() else 120, fantasy_loop, 'fantasy')
    every(lambda: 20 if any_live() else 180, all_matchups_loop, 'matchups')
    every(0.5, idle_loop, 'idle-screen')


def self_test():
    print("Hetty's Hideout dashboard self-test\n")
    checks = [('Hardware sensors (LibreHardwareMonitor)', read_hardware), ('Weather', weather_loop),
              ('NFL scoreboard', scoreboard_loop), ('Sleeper leagues', sleeper_setup), ('Sleeper matchup', fantasy_loop),
              ('Now playing', media_loop if MEDIA_OK else (lambda: (_ for _ in ()).throw(RuntimeError(MEDIA_ERR))))]
    for name, fn in checks:
        try:
            fn()
            print(f'  OK    {name}')
        except Exception as e:
            print(f'  FAIL  {name}: {e}')
    out = json.dumps(STATE, indent=2, default=str)
    with open(os.path.join(HERE, 'selftest.json'), 'w', encoding='utf-8') as f:
        f.write(out)
    try:
        sensors = read_hardware()
        with open(os.path.join(HERE, 'sensors.txt'), 'w', encoding='utf-8') as f:
            for s in sensors:
                f.write(f"{s['sid']}\t{s['type']}\t{s['text']}\t{s['raw']}\n")
    except Exception:
        pass
    print('\nDetails saved to selftest.json and sensors.txt')


if __name__ == '__main__':
    if '--test' in sys.argv:
        self_test()
        sys.exit(0)
    log.info('starting on port %s', CFG['port'])
    start_workers()
    host = '0.0.0.0' if CFG.get('allow_phone') else '127.0.0.1'
    try:
        ThreadingHTTPServer((host, CFG['port']), Handler).serve_forever()
    finally:
        idle_hide()
