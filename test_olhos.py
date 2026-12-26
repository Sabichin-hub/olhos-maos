import sys, pathlib, json
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import olhos_maos as o, vnc_persist

def req(cmd, args=None):
    return {'cmd': cmd, 'args': args or {}, 'token': o.token(True)}

def test_token_reject():
    try: o.handle({'cmd': 'ping', 'token': 'wrong'}); assert False
    except PermissionError: pass

def test_unknown_cmd():
    try: o.handle(req('nope')); assert False
    except ValueError: pass

def test_vnc_class(): assert hasattr(vnc_persist, 'VncPersist')

def test_ping_stats_version():
    r, cached = o.handle(req('ping'))
    assert r['version'] == '2.0-eficiente' and not cached
    s, _ = o.handle(req('stats'))
    for k in ('requests', 'cache_hits', 'uia_calls', 'uia_restarts', 'uia_worker_pid'):
        assert k in s

def test_batch_ms_por_comando():
    r, _ = o.handle(req('batch', {'commands': [
        {'cmd': 'ping'}, {'cmd': 'stats'}, {'cmd': 'log'}, {'cmd': 'nope'}]}))
    res = r['results']
    assert [x['ok'] for x in res] == [True, True, True, False]
    assert all('ms' in x for x in res)

def test_cache_windows_e_limpeza():
    calls = []
    orig = o.windows_list
    o.windows_list = lambda: calls.append(1) or [{'title': 'X'}]
    try:
        o.cache_clear()
        _, c1 = o.handle(req('windows'))
        _, c2 = o.handle(req('windows'))
        assert not c1 and c2 and len(calls) == 1
        o.cache_clear()  # clique/tecla/foco fazem isto via MUTATING
        _, c3 = o.handle(req('windows'))
        assert not c3 and len(calls) == 2
    finally:
        o.windows_list = orig; o.cache_clear()

def test_parse_shot_opcoes():
    cmd, args = o.parse_cmd(['shot', '--window', 'Bloco', '--scale', '0.5',
                             '--format', 'jpg', '--quality', 'small'])
    assert cmd == 'shot' and args == {'window': 'Bloco', 'scale': '0.5',
                                      'format': 'jpg', 'quality': 'small'}
