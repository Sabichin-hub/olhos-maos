#!/usr/bin/env python3
"""Olhos e Maos - agente local Visao PC. Loopback + token, painel e log visiveis."""
import argparse, ctypes, json, os, secrets, socket, subprocess, sys, threading, time
from pathlib import Path
BASE=Path(__file__).resolve().parent; HOST='127.0.0.1'; PORT=18765
TOKEN_FILE=BASE/'token.txt'; LOG_FILE=BASE/'olhos-maos.log'; SHOTS=BASE/'capturas'
def log(msg):
    line=f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        with LOG_FILE.open('a',encoding='utf-8') as f:f.write(line+'\n')
    except OSError:pass
    print(line,flush=True)
def token(create=False):
    if TOKEN_FILE.exists():return TOKEN_FILE.read_text().strip()
    if not create:return ''
    t=secrets.token_hex(24);TOKEN_FILE.write_text(t);return t
# --- Win32 helpers (ctypes) ---
def win():
    if sys.platform!='win32':raise RuntimeError('Windows only')
    return ctypes.windll.user32
def windows_list():
    u=win();out=[]
    CB=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    class R(ctypes.Structure):_fields_=[(n,ctypes.c_long) for n in ('l','t','r','b')]
    def cb(h,_):
        if not u.IsWindowVisible(h):return True
        n=u.GetWindowTextLengthW(h)
        if n==0:return True
        buf=ctypes.create_unicode_buffer(n+1);u.GetWindowTextW(h,buf,n+1)
        pid=ctypes.c_ulong();u.GetWindowThreadProcessId(h,ctypes.byref(pid));r=R();u.GetWindowRect(h,ctypes.byref(r))
        out.append({'title':buf.value,'pid':pid.value,'rect':[r.l,r.t,r.r,r.b],'minimized':bool(u.IsIconic(h))});return True
    u.EnumWindows(CB(cb),0);return out
def find(title):
    for w in windows_list():
        if title.lower() in w['title'].lower():return w
    raise LookupError(f'window not found: {title}')
def shot(args):
    from PIL import ImageGrab
    SHOTS.mkdir(exist_ok=True);box=None
    if args.get('window'):
        r=find(args['window'])['rect'];box=tuple(r)
    elif args.get('region'):box=tuple(int(x) for x in args['region'].split(','))
    img=ImageGrab.grab(bbox=box,all_screens=True)
    out=Path(args.get('out') or SHOTS/f"shot-{int(time.time())}.png")
    if not out.is_absolute():out=BASE/out
    img.save(out);return {'path':str(out),'size':list(img.size)}
def ps(script):
    p=subprocess.run(['powershell','-NoProfile','-Command',script],capture_output=True,text=True,timeout=30)
    if p.returncode:raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    return p.stdout.strip()
def uia(title,mode):
    t=title.replace("'","''")
    pre=f"Add-Type -AssemblyName UIAutomationClient;Add-Type -AssemblyName UIAutomationTypes;$root=[System.Windows.Automation.AutomationElement]::RootElement;$cond=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty,'{t}');$w=$root.FindFirst([System.Windows.Automation.TreeScope]::Children,$cond);if(-not $w){{$all=$root.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition);foreach($e in $all){{if($e.Current.Name -like '*{t}*'){{$w=$e;break}}}}}};if(-not $w){{throw 'window not found'}};"
    if mode=='controls':
        s=pre+"$els=$w.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition);$o=@();$i=0;foreach($e in $els){if($i-ge 300){break};$r=$e.Current.BoundingRectangle;$o+=@{name=$e.Current.Name;type=$e.Current.ControlType.ProgrammaticName;class=$e.Current.ClassName;rect=@([int]$r.X,[int]$r.Y,[int]($r.X+$r.Width),[int]($r.Y+$r.Height));enabled=$e.Current.IsEnabled};$i++};$o|ConvertTo-Json -Compress"
        return json.loads(ps(s) or '[]')
    s=pre+"$els=$w.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition);foreach($e in $els){$p=$null;if($e.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,[ref]$p)){$p.Current.Value}}"
    return {'text':ps(s)}
def click_xy(x,y):
    u=win();cx,cy=ctypes.c_long(),ctypes.c_long()
    # smooth move
    class P(ctypes.Structure):_fields_=[('x',ctypes.c_long),('y',ctypes.c_long)]
    p=P();u.GetCursorPos(ctypes.byref(p))
    for i in range(1,21):
        u.SetCursorPos(int(p.x+(x-p.x)*i/20),int(p.y+(y-p.y)*i/20));time.sleep(.01)
    time.sleep(.15);u.mouse_event(2,0,0,0,0);u.mouse_event(4,0,0,0,0);return {'x':x,'y':y}
def handle(req):
    cmd,args=req.get('cmd'),req.get('args') or {}
    if req.get('token')!=token():raise PermissionError('bad token')
    log(f"{cmd} {args}")
    if cmd=='ping':return {'pid':os.getpid(),'session':ctypes.windll.kernel32.WTSGetActiveConsoleSessionId() if sys.platform=='win32' else None,'host':HOST,'port':PORT}
    if cmd=='windows':return windows_list()
    if cmd=='shot':return shot(args)
    if cmd=='controls':return uia(args['title'],'controls')
    if cmd=='value':return uia(args['title'],'value')
    if cmd=='focus':
        w=find(args['title']);u=win()
        # find hwnd by title enum again via FindWindow partial not possible; use ps
        ps(f"(New-Object -ComObject WScript.Shell).AppActivate('{args['title'].replace(chr(39),chr(39)*2)}')");return w
    if cmd=='click-xy':return click_xy(int(args['x']),int(args['y']))
    if cmd=='click-name':
        for c in uia(args['title'],'controls'):
            if args['name'].lower() in (c.get('name') or '').lower():
                r=c['rect'];return click_xy((r[0]+r[2])//2,(r[1]+r[3])//2)
        raise LookupError('element not found')
    if cmd=='type':
        # Unicode via clipboard-free SendKeys escaping is unreliable; use PowerShell SendKeys with escaped text
        t=args['text'].replace("'","''").replace('+','{+}').replace('^','{^}').replace('%','{%}').replace('~','{~}').replace('(','{(}').replace(')','{)}')
        ps(f"Add-Type -AssemblyName System.Windows.Forms;[System.Windows.Forms.SendKeys]::SendWait('{t}')");return {'chars':len(args['text'])}
    if cmd=='key':
        m={'enter':'{ENTER}','esc':'{ESC}','tab':'{TAB}','ctrl+s':'^s','alt+f4':'%{F4}'}
        k=m.get(args['key'].lower(),args['key'])
        ps(f"Add-Type -AssemblyName System.Windows.Forms;[System.Windows.Forms.SendKeys]::SendWait('{k}')");return {'key':args['key']}
    if cmd=='open':subprocess.Popen(args['program'],shell=True);return {'opened':args['program']}
    if cmd=='log':return {'lines':LOG_FILE.read_text(encoding='utf-8',errors='ignore').splitlines()[-100:] if LOG_FILE.exists() else []}
    raise ValueError(f'unknown cmd {cmd}')
def panel():
    try:
        import tkinter as tk
        r=tk.Tk();r.title('Olhos e Maos - Visao PC');r.geometry('520x320')
        t=tk.Text(r);t.pack(fill='both',expand=True)
        def refresh():
            t.delete('1.0','end');t.insert('end','\n'.join(LOG_FILE.read_text(encoding='utf-8',errors='ignore').splitlines()[-30:]) if LOG_FILE.exists() else '');r.after(1000,refresh)
        refresh();r.mainloop()
    except Exception as e:log(f'panel unavailable: {e}')
def serve():
    token(True);log(f'agent start pid={os.getpid()} {HOST}:{PORT}')
    threading.Thread(target=panel,daemon=True).start()
    s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind((HOST,PORT));s.listen(5)
    while True:
        c,_=s.accept()
        with c:
            data=b''
            while not data.endswith(b'\n'):
                chunk=c.recv(65536)
                if not chunk:break
                data+=chunk
            try:resp={'ok':True,'result':handle(json.loads(data or b'{}'))}
            except Exception as e:resp={'ok':False,'error':str(e)};log(f'ERROR {e}')
            c.sendall((json.dumps(resp,ensure_ascii=False)+'\n').encode())
def call(cmd,args):
    req={'cmd':cmd,'args':args,'token':token()}
    with socket.create_connection((HOST,PORT),timeout=30) as s:
        s.sendall((json.dumps(req)+'\n').encode());data=b''
        while not data.endswith(b'\n'):
            chunk=s.recv(65536)
            if not chunk:break
            data+=chunk
    return json.loads(data)
def main():
    a=sys.argv[1:]
    if a and a[0]=='serve':serve();return
    if not a:print(__doc__);return
    cmd=a[0];args={}
    if cmd=='shot':
        i=1
        while i<len(a):
            if a[i]=='--window':args['window']=a[i+1];i+=2
            elif a[i]=='--region':args['region']=a[i+1];i+=2
            else:args['out']=a[i];i+=1
    elif cmd in ('controls','value','focus'):args['title']=a[1]
    elif cmd=='click-name':args={'title':a[1],'name':a[2]}
    elif cmd=='click-xy':args={'x':int(a[1]),'y':int(a[2])}
    elif cmd=='type':args['text']=' '.join(a[1:])
    elif cmd=='key':args['key']=a[1]
    elif cmd=='open':args['program']=' '.join(a[1:])
    print(json.dumps(call(cmd,args),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
