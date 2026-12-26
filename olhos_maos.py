#!/usr/bin/env python3
"""Olhos e Maos v2.0-eficiente - agente local Visao PC.

Loopback + token, painel e log visiveis. Eficiencia v2:
- batch: varios comandos numa so ligacao reutilizada, ms por comando
- worker PowerShell UIA persistente (arranca com o servico, timeout 25s,
  um reinicio automatico se falhar/expirar)
- cache curta: janelas 0.4s, controlos/find 2s, texto 0.8s; clique/tecla/
  escrita/foco/abrir limpa a cache; resposta marca cached
- captura regiao/janela, PNG nivel 1, --quality small, --scale, --format jpg
- foco verificado por polling ate 0.8s; clique devolve cursor + 1o plano
- --fast opcional (omissao: visivel/acompanhavel), stats, --timeout N, UTF-8
Menu/servico deve falar JSON direto ao agente (sem CLI): ver OLHOS-MAOS-TRAY.ps1
"""
import ctypes, json, os, secrets, socket, subprocess, sys, threading, time
from pathlib import Path
BASE = Path(__file__).resolve().parent; HOST = '127.0.0.1'; PORT = 18765
VERSION = '2.0-eficiente'
TOKEN_FILE = BASE / 'token.txt'; LOG_FILE = BASE / 'olhos-maos.log'; SHOTS = BASE / 'capturas'
WORKER_PS1 = BASE / 'uia-worker.ps1'
START = time.time()
STATS = {'requests': 0, 'cache_hits': 0, 'uia_calls': 0, 'uia_restarts': 0}
CACHE = {}          # key -> (expira_em, valor)
CACHE_TTL = {'windows': 0.4, 'controls': 2.0, 'value': 0.8}
_lock = threading.Lock()

def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        with LOG_FILE.open('a', encoding='utf-8') as f: f.write(line + '\n')
    except OSError: pass
    print(line, flush=True)

def token(create=False):
    if TOKEN_FILE.exists(): return TOKEN_FILE.read_text().strip()
    if not create: return ''
    t = secrets.token_hex(24); TOKEN_FILE.write_text(t); return t

# --- cache curta ---
def cache_get(key):
    hit = CACHE.get(key)
    if hit and time.time() < hit[0]:
        STATS['cache_hits'] += 1
        return hit[1], True
    return None, False

def cache_put(key, kind, value):
    CACHE[key] = (time.time() + CACHE_TTL[kind], value)
    return value

def cache_clear():
    CACHE.clear()

# --- Win32 helpers (ctypes) ---
def win():
    if sys.platform != 'win32': raise RuntimeError('Windows only')
    return ctypes.windll.user32

class _R(ctypes.Structure): _fields_ = [(n, ctypes.c_long) for n in ('l', 't', 'r', 'b')]
class _P(ctypes.Structure): _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

def _title_of(u, h):
    n = u.GetWindowTextLengthW(h)
    if n == 0: return ''
    buf = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, buf, n + 1)
    return buf.value

def windows_list():
    u = win(); out = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        if not u.IsWindowVisible(h): return True
        title = _title_of(u, h)
        if not title: return True
        pid = ctypes.c_ulong(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        r = _R(); u.GetWindowRect(h, ctypes.byref(r))
        out.append({'title': title, 'pid': pid.value, 'hwnd': h,
                    'rect': [r.l, r.t, r.r, r.b], 'minimized': bool(u.IsIconic(h))})
        return True
    u.EnumWindows(CB(cb), 0); return out

def find(title):
    for w in windows_list():
        if title.lower() in w['title'].lower(): return w
    raise LookupError(f'window not found: {title}')

def foreground():
    u = win(); h = u.GetForegroundWindow()
    pid = ctypes.c_ulong(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
    p = _P(); u.GetCursorPos(ctypes.byref(p))
    return {'title': _title_of(u, h), 'pid': pid.value, 'cursor': [p.x, p.y]}

def shot(args):
    from PIL import ImageGrab
    SHOTS.mkdir(exist_ok=True); box = None
    if args.get('window'):
        box = tuple(find(args['window'])['rect'])
    elif args.get('region'):
        box = tuple(int(x) for x in args['region'].split(','))
    img = ImageGrab.grab(bbox=box, all_screens=True)
    scale = float(args.get('scale') or 1)
    if args.get('quality') == 'small' and scale == 1: scale = 0.5
    if scale != 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))
    fmt = (args.get('format') or 'png').lower()
    if fmt == 'jpeg': fmt = 'jpg'
    out = Path(args.get('out') or SHOTS / f"shot-{int(time.time())}.{fmt}")
    if not out.is_absolute(): out = BASE / out
    if fmt == 'jpg':
        img.convert('RGB').save(out, 'JPEG', quality=50 if args.get('quality') == 'small' else 72)
    else:
        img.save(out, 'PNG', compress_level=1)
    return {'path': str(out), 'size': list(img.size), 'format': fmt,
            'bytes': out.stat().st_size}

# --- worker UIA persistente ---
class UiaWorker:
    """PowerShell com UIAutomationClient carregado; JSON-lines stdin/stdout."""
    def __init__(self):
        self.proc = None; self.lock = threading.Lock()
    @property
    def pid(self):
        return self.proc.pid if self.proc and self.proc.poll() is None else None
    def _start(self):
        self.proc = subprocess.Popen(
            ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(WORKER_PS1)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', bufsize=1)
        ready = self._readline(25)
        if not ready or not json.loads(ready).get('ready'):
            raise RuntimeError('uia worker nao arrancou')
        log(f'uia worker start pid={self.proc.pid}')
    def _readline(self, timeout):
        # leitura com timeout via thread (stdout pipe nao tem select no Windows)
        box = {}
        def rd(): box['line'] = self.proc.stdout.readline()
        t = threading.Thread(target=rd, daemon=True); t.start(); t.join(timeout)
        if t.is_alive(): raise TimeoutError(f'uia worker timeout {timeout}s')
        return box.get('line', '')
    def _call_once(self, title, mode):
        if self.pid is None: self._start()
        self.proc.stdin.write(json.dumps({'title': title, 'mode': mode}) + '\n')
        self.proc.stdin.flush()
        line = self._readline(25)
        if not line: raise RuntimeError('uia worker fechou')
        resp = json.loads(line)
        if not resp.get('ok'): raise RuntimeError(resp.get('error', 'uia error'))
        return resp['result']
    def call(self, title, mode):
        with self.lock:
            STATS['uia_calls'] += 1
            try:
                return self._call_once(title, mode)
            except Exception as e:
                # um reinicio automatico se falhar/expirar
                log(f'uia worker falhou ({e}); a reiniciar uma vez')
                STATS['uia_restarts'] += 1
                try:
                    if self.proc: self.proc.kill()
                except OSError: pass
                self.proc = None
                return self._call_once(title, mode)

UIA = UiaWorker()

def ps(script):
    p = subprocess.run(['powershell', '-NoProfile', '-Command', script],
                       capture_output=True, text=True, encoding='utf-8', timeout=30)
    if p.returncode: raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    return p.stdout.strip()

def click_xy(x, y, fast=False):
    u = win()
    if fast:
        u.SetCursorPos(x, y)
    else:
        p = _P(); u.GetCursorPos(ctypes.byref(p))
        for i in range(1, 21):
            u.SetCursorPos(int(p.x + (x - p.x) * i / 20), int(p.y + (y - p.y) * i / 20))
            time.sleep(.01)
        time.sleep(.15)
    u.mouse_event(2, 0, 0, 0, 0); u.mouse_event(4, 0, 0, 0, 0)
    time.sleep(.05)
    fg = foreground()
    return {'x': x, 'y': y, 'cursor': fg['cursor'],
            'foreground': {'title': fg['title'], 'pid': fg['pid']}}

def do_focus(title):
    w = find(title); u = win()
    if w['minimized']: u.ShowWindow(w['hwnd'], 9)  # SW_RESTORE
    u.SetForegroundWindow(w['hwnd'])
    deadline = time.time() + 0.8   # polling, sem espera fixa
    while time.time() < deadline:
        if title.lower() in foreground()['title'].lower():
            return {**w, 'focused': True}
        time.sleep(0.05)
    return {**w, 'focused': title.lower() in foreground()['title'].lower()}

MUTATING = {'click-xy', 'click-name', 'type', 'key', 'focus', 'open'}

def handle(req):
    """Devolve (resultado, cached). Levanta excecao em erro."""
    cmd, args = req.get('cmd'), req.get('args') or {}
    if req.get('token') != token(): raise PermissionError('bad token')
    STATS['requests'] += 1
    log(f"{cmd} {args}")
    if cmd in MUTATING: cache_clear()
    if cmd == 'ping':
        return {'pid': os.getpid(), 'version': VERSION,
                'session': ctypes.windll.kernel32.WTSGetActiveConsoleSessionId() if sys.platform == 'win32' else None,
                'host': HOST, 'port': PORT, 'uia_worker_pid': UIA.pid}, False
    if cmd == 'stats':
        return {**STATS, 'version': VERSION, 'pid': os.getpid(),
                'uia_worker_pid': UIA.pid, 'cache_entries': len(CACHE),
                'uptime_s': round(time.time() - START, 1)}, False
    if cmd == 'windows':
        v, hit = cache_get('windows')
        return (v, True) if hit else (cache_put('windows', 'windows', windows_list()), False)
    if cmd == 'shot': return shot(args), False
    if cmd in ('controls', 'value'):
        key = f"{cmd}:{args['title'].lower()}"
        v, hit = cache_get(key)
        if hit: return v, True
        return cache_put(key, cmd, UIA.call(args['title'], cmd)), False
    if cmd == 'focus': return do_focus(args['title']), False
    if cmd == 'click-xy':
        return click_xy(int(args['x']), int(args['y']), bool(args.get('fast'))), False
    if cmd == 'click-name':
        controls, _ = handle({'cmd': 'controls', 'args': {'title': args['title']}, 'token': req['token']})
        for c in controls:
            if args['name'].lower() in (c.get('name') or '').lower():
                r = c['rect']
                res = click_xy((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, bool(args.get('fast')))
                res['element'] = c.get('name')
                return res, False
        raise LookupError('element not found')
    if cmd == 'type':
        t = args['text'].replace("'", "''")
        for a, b in [('+', '{+}'), ('^', '{^}'), ('%', '{%}'), ('~', '{~}'), ('(', '{(}'), (')', '{)}')]:
            t = t.replace(a, b)
        ps(f"Add-Type -AssemblyName System.Windows.Forms;[System.Windows.Forms.SendKeys]::SendWait('{t}')")
        return {'chars': len(args['text'])}, False
    if cmd == 'key':
        m = {'enter': '{ENTER}', 'esc': '{ESC}', 'tab': '{TAB}', 'ctrl+s': '^s', 'alt+f4': '%{F4}'}
        k = m.get(args['key'].lower(), args['key'])
        ps(f"Add-Type -AssemblyName System.Windows.Forms;[System.Windows.Forms.SendKeys]::SendWait('{k}')")
        return {'key': args['key']}, False
    if cmd == 'open':
        subprocess.Popen(args['program'], shell=True)
        return {'opened': args['program']}, False
    if cmd == 'log':
        return {'lines': LOG_FILE.read_text(encoding='utf-8', errors='ignore').splitlines()[-100:]
                if LOG_FILE.exists() else []}, False
    if cmd == 'batch':
        results = []
        for sub in args.get('commands') or []:
            t0 = time.time()
            try:
                r, cached = handle({'cmd': sub.get('cmd'), 'args': sub.get('args') or {},
                                    'token': req['token']})
                results.append({'cmd': sub.get('cmd'), 'ok': True, 'result': r,
                                'cached': cached, 'ms': round((time.time() - t0) * 1000, 1)})
            except Exception as e:
                results.append({'cmd': sub.get('cmd'), 'ok': False, 'error': str(e),
                                'ms': round((time.time() - t0) * 1000, 1)})
        return {'results': results}, False
    raise ValueError(f'unknown cmd {cmd}')

def panel():
    try:
        import tkinter as tk
        r = tk.Tk(); r.title('Olhos e Maos - Visao PC'); r.geometry('520x320')
        t = tk.Text(r); t.pack(fill='both', expand=True)
        def refresh():
            t.delete('1.0', 'end')
            t.insert('end', '\n'.join(LOG_FILE.read_text(encoding='utf-8', errors='ignore').splitlines()[-30:])
                     if LOG_FILE.exists() else '')
            r.after(1000, refresh)
        refresh(); r.mainloop()
    except Exception as e: log(f'panel unavailable: {e}')

def serve_client(c):
    """Varios pedidos JSON-lines na mesma ligacao reutilizada."""
    with c:
        buf = b''
        while True:
            while b'\n' not in buf:
                chunk = c.recv(65536)
                if not chunk: return
                buf += chunk
            line, buf = buf.split(b'\n', 1)
            if not line.strip(): continue
            t0 = time.time()
            try:
                result, cached = handle(json.loads(line))
                resp = {'ok': True, 'result': result, 'cached': cached}
            except Exception as e:
                resp = {'ok': False, 'error': str(e)}; log(f'ERROR {e}')
            resp['ms'] = round((time.time() - t0) * 1000, 1)
            c.sendall((json.dumps(resp, ensure_ascii=False) + '\n').encode('utf-8'))

def serve():
    token(True); log(f'agent start pid={os.getpid()} v{VERSION} {HOST}:{PORT}')
    # worker UIA arranca com o servico (1a chamada nao paga o arranque)
    def warm():
        try:
            with UIA.lock: UIA._start()
        except Exception as e: log(f'uia worker warm-up falhou: {e}')
    threading.Thread(target=warm, daemon=True).start()
    threading.Thread(target=panel, daemon=True).start()
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((HOST, PORT)); s.listen(5)
    while True:
        c, _ = s.accept()
        threading.Thread(target=serve_client, args=(c,), daemon=True).start()

# --- CLI (fino; batch reutiliza uma so ligacao) ---
class Client:
    def __init__(self, timeout=30):
        self.timeout = timeout; self.sock = None; self.buf = b''
    def _connect(self):
        try:
            self.sock = socket.create_connection((HOST, PORT), timeout=self.timeout)
        except OSError as e:
            raise SystemExit(f'erro: agente nao responde em {HOST}:{PORT} ({e}); '
                             f'arranca o servico Olhos e Maos')
        self.sock.settimeout(self.timeout)
    def call(self, cmd, args):
        if self.sock is None: self._connect()
        req = {'cmd': cmd, 'args': args, 'token': token()}
        try:
            self.sock.sendall((json.dumps(req, ensure_ascii=False) + '\n').encode('utf-8'))
            while b'\n' not in self.buf:
                chunk = self.sock.recv(262144)
                if not chunk: raise ConnectionError('agente fechou a ligacao')
                self.buf += chunk
        except socket.timeout:
            raise SystemExit(f'erro: timeout de {self.timeout}s a espera do agente ({cmd})')
        line, self.buf = self.buf.split(b'\n', 1)
        return json.loads(line.decode('utf-8'))
    def close(self):
        if self.sock: self.sock.close()

def parse_cmd(a):
    """argv de um comando -> (cmd, args)."""
    cmd, args, rest = a[0], {}, a[1:]
    if cmd == 'shot':
        i = 0
        while i < len(rest):
            if rest[i] in ('--window', '--region', '--quality', '--scale', '--format'):
                args[rest[i][2:]] = rest[i + 1]; i += 2
            else:
                args['out'] = rest[i]; i += 1
    elif cmd in ('controls', 'value', 'focus'): args['title'] = rest[0]
    elif cmd == 'click-name': args = {'title': rest[0], 'name': rest[1]}
    elif cmd == 'click-xy': args = {'x': int(rest[0]), 'y': int(rest[1])}
    elif cmd == 'type': args['text'] = ' '.join(rest)
    elif cmd == 'key': args['key'] = rest[0]
    elif cmd == 'open': args['program'] = ' '.join(rest)
    return cmd, args

def main():
    for stream in (sys.stdout, sys.stderr):
        try: stream.reconfigure(encoding='utf-8')
        except Exception: pass
    a = sys.argv[1:]
    if a and a[0] == 'serve': serve(); return
    if not a: print(__doc__); return
    timeout, fast = 30, False
    while a and a[0] in ('--timeout', '--fast'):
        if a[0] == '--timeout': timeout = float(a[1]); a = a[2:]
        else: fast = True; a = a[1:]
    if '--fast' in a: fast = True; a = [x for x in a if x != '--fast']
    cli = Client(timeout)
    try:
        if a[0] == 'batch':
            # batch ping windows log  |  batch --stdin (JSON-lines ou array)
            if len(a) > 1 and a[1] == '--stdin':
                raw = sys.stdin.read().strip()
                subs = json.loads(raw) if raw.startswith('[') else \
                    [json.loads(l) for l in raw.splitlines() if l.strip()]
                commands = [{'cmd': s['cmd'], 'args': s.get('args') or {}} for s in subs]
            else:
                commands = [{'cmd': c, 'args': {}} for c in a[1:]]
            t0 = time.time()
            resp = cli.call('batch', {'commands': commands})
            resp['total_ms'] = round((time.time() - t0) * 1000, 1)
            print(json.dumps(resp, ensure_ascii=False, indent=2))
        else:
            cmd, args = parse_cmd(a)
            if fast: args['fast'] = True
            print(json.dumps(cli.call(cmd, args), ensure_ascii=False, indent=2))
    finally:
        cli.close()

if __name__ == '__main__': main()
