
import sys,pathlib,json
sys.path.insert(0,str(pathlib.Path(__file__).parents[1]))
import olhos_maos as o, vnc_persist
def test_token_reject():
    try:o.handle({'cmd':'ping','token':'wrong'});assert False
    except PermissionError:pass
def test_unknown_cmd():
    try:o.handle({'cmd':'nope','token':o.token(True)});assert False
    except ValueError:pass
def test_vnc_class():assert hasattr(vnc_persist,'VncPersist')
