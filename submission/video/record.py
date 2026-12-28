"""Record the demo: a real Chrome window, the real mouse, one take, timed to the voice.

    python submission/video/record.py          keep your hands off the mouse until it says DONE
Every click goes through the Windows cursor to the real app. Nothing on screen is staged or edited.
"""
import ctypes,http.server,json,math,os,random,shutil,subprocess,sys,tempfile,threading,time,urllib.request
from pathlib import Path
ctypes.windll.shcore.SetProcessDpiAwareness(2)
import pyautogui
from playwright.sync_api import sync_playwright
pyautogui.PAUSE=0;pyautogui.FAILSAFE=True
D=Path(__file__).resolve().parent;ROOT=D.parents[1];APP=8000;PAGES=8001;CDP=9333
CHROME=r"C:\Program Files\Google\Chrome\Application\chrome.exe"
C={c["key"]:c for c in json.loads((D/"cues.json").read_text(encoding="utf-8"))["cues"]};WORDS=json.loads((D/"cues.json").read_text(encoding="utf-8"))["words"]
def word(key,w,n=1):
    """When a word is spoken inside a line."""
    hits=[t for t,x in WORDS if C[key]["start"]-.01<=t<=C[key]["end"] and w.casefold() in x.casefold()];return hits[n-1]
def api(path,body=None):
    r=urllib.request.Request(f"http://127.0.0.1:{APP}{path}",data=None if body is None else json.dumps(body).encode(),headers={"content-type":"application/json"});return json.load(urllib.request.urlopen(r,timeout=30))
def pages():
    s=json.loads((ROOT/"results/scans_ocr.json").read_text(encoding="utf-8"))["summary"];r=json.loads((ROOT/"results/real_certs_ocr.json").read_text(encoding="utf-8"))["summary"]["all"]["absent_not_invented"]
    t=(D/"results.template.html").read_text(encoding="utf-8")
    for k,v in {"PASSED":s["broken_marked_complete"]["count"],"BROKEN":s["broken_marked_complete"]["n"],"PACKETS":s["packets"],"INVENTED":r["n"]-r["count"],"ABSENT":r["n"]}.items():t=t.replace("{{"+k+"}}",str(v))
    return {"/":(D/"opening.html").read_text(encoding="utf-8"),"/results":t}
class Pages(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b=PAGE.get(self.path);self.send_response(200 if b else 404);self.send_header("Content-Type","text/html; charset=utf-8");self.end_headers();self.wfile.write((b or "").encode())
    def log_message(self,*a):pass

def push(x,y):
    """Real mouse input, so Windows shows the pointer just as it does for a hand on a mouse."""
    u=ctypes.windll.user32;w,h=u.GetSystemMetrics(0),u.GetSystemMetrics(1);u.mouse_event(0x8001,int(x*65535/(w-1)+.5),int(y*65535/(h-1)+.5),0,0)
def close(cap):
    """Finish the file. The recorder only notices the request when the picture changes, so nudge the pointer."""
    for i in range(40):
        if cap.poll() is not None:return
        x,y=pyautogui.position();push(x+(3 if i%2 else -3),y);time.sleep(.15)
    cap.terminate()  # the file is still complete up to this moment
class Hand:
    """Moves the real cursor along a slightly curved path that starts and stops gently."""
    def __init__(self):self.origin=None;self.scale=1
    def calibrate(self,pg):
        pg.bring_to_front();pg.evaluate("()=>{window.__m=null;addEventListener('mousemove',e=>window.__m=[e.clientX,e.clientY,devicePixelRatio])}")
        for x,y in ((700,520),(760,560)):push(x,y);time.sleep(.2)
        m=pg.evaluate("()=>window.__m");assert m,"the Chrome window is not in front";self.scale=m[2];self.origin=(760-m[0]*m[2],560-m[1]*m[2])
    def at(self,box,fx=.5,fy=.5):return self.origin[0]+(box["x"]+box["width"]*fx)*self.scale,self.origin[1]+(box["y"]+box["height"]*fy)*self.scale
    def go(self,x,y,secs=.6):
        x0,y0=pyautogui.position();d=math.hypot(x-x0,y-y0);bend=min(60,d*.08)*random.choice((-1,1));t0=time.perf_counter()
        nx,ny=(-(y-y0)/d,(x-x0)/d) if d else (0,0)
        while (u:=(time.perf_counter()-t0)/secs)<1:
            e=u*u*u*(u*(6*u-15)+10);b=math.sin(math.pi*e)*bend;push(x0+(x-x0)*e+nx*b,y0+(y-y0)*e+ny*b);time.sleep(1/60)
        push(x,y)
    def on(self,loc,secs=.6,fx=.5,fy=.5):self.go(*self.at(loc.bounding_box(),fx,fy),secs)
    def click(self,loc=None,secs=.6,fx=.5,fy=.5):
        if loc is not None:self.on(loc,secs,fx,fy)
        time.sleep(.06);pyautogui.mouseDown();time.sleep(.07);pyautogui.mouseUp()

def rect(h):
    from ctypes import wintypes
    r=wintypes.RECT();ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(h),ctypes.byref(r));return r.left,r.top,r.right,r.bottom
def dialog():
    """The file window Windows opens for the upload."""
    u=ctypes.windll.user32
    for _ in range(60):
        h=u.FindWindowW("#32770","Open")
        if h and u.IsWindowVisible(h):return h
        time.sleep(.05)
    raise RuntimeError("the file window did not open")
def open_button(dlg):
    u=ctypes.windll.user32;found=[]
    @ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def each(h,_):
        t=ctypes.create_unicode_buffer(60);c=ctypes.create_unicode_buffer(60);u.GetWindowTextW(ctypes.c_void_p(h),t,60);u.GetClassNameW(ctypes.c_void_p(h),c,60)
        if c.value=="Button" and t.value.replace("&","")=="Open":found.append(h)
        return True
    u.EnumChildWindows(ctypes.c_void_p(dlg),each,0);assert found,"no Open button";return found[0]
def window_of(pid):
    """The top-level Chrome window that belongs to this recording and nothing else."""
    u=ctypes.windll.user32;found=[]
    @ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def each(h,_):
        q=ctypes.c_ulong();u.GetWindowThreadProcessId(ctypes.c_void_p(h),ctypes.byref(q))
        if q.value==pid and u.IsWindowVisible(ctypes.c_void_p(h)) and u.GetWindowTextLengthW(ctypes.c_void_p(h)):found.append(h)
        return True
    u.EnumWindows(each,0);assert found,"recording window not found";return found[0]
def main(dry=False):
    global PAGE;PAGE=pages();tmp=Path(tempfile.mkdtemp(prefix="kadi_take_"))
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1",PAGES),Pages).serve_forever,daemon=True).start()
    env={**os.environ,"KADI_STORAGE":str(tmp/"store"),"KADI_PORT":str(APP),"KADI_READER":"ocr"}
    server=subprocess.Popen([sys.executable,"-W","ignore","-m","kadi"],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x8000);chrome=cap=None;log=[]
    try:
        for _ in range(80):
            try:api("/api/health");break
            except OSError:time.sleep(.5)
        j=api("/api/demo/complete",{});rename=j["delivery_id"]
        while api("/api/jobs/"+j["job_id"])["status"] not in("complete","failed"):time.sleep(.5)
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{APP}/api/deliveries/{rename}",data=b'{"title":"Good delivery"}',headers={"content-type":"application/json"},method="PATCH"))
        time.sleep(12)  # let the processor cool, so the live reading runs at its normal speed
        prefs=tmp/"profile/Default";prefs.mkdir(parents=True);(prefs/"Preferences").write_text(json.dumps({"selectfile":{"last_directory":str(ROOT.parent/"Delivery papers")},"browser":{"has_seen_welcome_page":True}}),encoding="utf-8")
        chrome=subprocess.Popen([CHROME,f"--user-data-dir={tmp/'profile'}",f"--remote-debugging-port={CDP}","--no-first-run","--no-default-browser-check","--disable-features=Translate,MediaRouter,ChromeWhatsNewUI","--disable-sync","--disable-default-apps","--no-service-autorun","--disable-search-engine-choice-screen","--hide-crash-restore-bubble","--start-maximized","--force-device-scale-factor=1.25",f"http://127.0.0.1:{PAGES}/"])
        with sync_playwright() as p:
            for _ in range(40):
                try:b=p.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP}");break
                except Exception:time.sleep(.5)
            ctx=b.contexts[0];first=next(x for x in ctx.pages if str(PAGES) in x.url);app=ctx.new_page();app.goto(f"http://127.0.0.1:{APP}/");app.wait_for_selector(".sample");res=ctx.new_page();res.goto(f"http://127.0.0.1:{PAGES}/results")
            first.bring_to_front();h=Hand();time.sleep(1);h.calibrate(first)
            rel=lambda k,w,n=1:round(word(k,w,n)-C[k]["start"],2)
            first.evaluate("a=>{AT=a}",{"count":rel("p1","More"),"kids":rel("p2","twenty"),"ok":rel("p3","correct"),"lid":rel("p3","opened")})
            hwnd=window_of(chrome.pid);out=D/"take.mkv"
            x0,y0,x1,y1=rect(hwnd);x0,y0=max(0,x0),max(0,y0);w=(min(1920,x1)-x0)//2*2;hh=(min(1080,y1)-y0)//2*2
            graph=f"gfxcapture=monitor_idx=0:capture_cursor=1:display_border=0:max_framerate=30,hwdownload,format=bgra,crop={w}:{hh}:{x0}:{y0},format=yuv420p"
            h.go(1500,930,.3)
            if not dry:
                cap=subprocess.Popen(["ffmpeg","-y","-v","error","-filter_complex",graph,"-r","30","-c:v","libx264","-preset","ultrafast","-crf","15","-threads","2",str(out)],stdin=subprocess.PIPE,stderr=open(tmp/"ff.txt","w"));time.sleep(2.5)
                if cap.poll() is not None:raise RuntimeError((tmp/"ff.txt").read_text())
            first.evaluate("()=>cue('p1')");T=time.perf_counter()
            now=lambda:time.perf_counter()-T
            shift=[0.0]
            def until(t):
                d=t+shift[0]-now();log.append((round(t,2),round(d,2)))
                if d>0:time.sleep(d)
            S=lambda k:C[k]["start"]
            for k in("p2","p3","p4"):until(S(k)-.12);first.evaluate(f"()=>cue('{k}')")
            # the live product
            until(S("a1")-.3);app.bring_to_front();h.on(app.locator(".drop strong"),.7)
            until(word("a1","add")-.15);h.click()                       # opens the real Windows file window
            dlg=dialog();r=rect(dlg);seen=now();until(word("a1","select")-.75);h.go(r[0]+(r[2]-r[0])*.52,r[1]+(r[3]-r[1])*.36,.55);h.click();time.sleep(.12)
            until(word("a1","all")-.05);pyautogui.hotkey("ctrl","a");ok=rect(open_button(dlg));until(word("a1","files")-.35);h.go((ok[0]+ok[2])/2,(ok[1]+ok[3])/2,.5);h.click();started=now();gone=now()+.45
            app.wait_for_selector(".tile");tiles=app.locator(".tile");tile=lambda n:tiles.filter(has=app.locator(f"img[alt^='{n}']")).first
            until(word("a2","certificate")-.35);h.on(tile("Certificate"),.4,.5,.4);until(word("a2","invoices")-.35);h.on(tile("Invoice 2"),.35,.5,.4);until(word("a2","licences")-.45);h.on(tile("Licence 2"),.45,.5,.4);until(word("a2","label")-.45);h.on(tile("Drum label"),.45,.5,.4)
            until(S("a3")+.2);h.on(tiles.nth(5),.9,.5,.4);until(S("a3")+3);h.on(tiles.nth(2),.9,.5,.4);until(S("a4")-.1);h.on(app.locator(".scan-head"),.8,.6,.6);until(S("a6")+.3);h.on(tile("Drum label"),1.0,.5,.4);until(word("a6","companies")-.4);h.on(tile("Licence 3"),.9,.5,.4);until(S("a5"));h.on(tiles.nth(6),.9,.5,.4) if app.locator(".tile").count() else None
            app.wait_for_selector(".road",timeout=60000);ready=now();print(f"read 13 pages in {ready-started:.1f} s; result at {ready:.1f}, line starts at {S('r1'):.1f}")
            shift[0]=max(0.0,ready+.15-S("r1"));legs=app.locator(".leg");stops=app.locator(".stop");main_=app.locator(".leg.main")
            h.on(stops.first,.5,.5,.3);until(S("r1")+.9);h.on(legs.nth(0),.5,.5,.4);until(word("r1","three")-.7);h.on(main_,.7,.5,.5)
            until(S("r2")+.2);h.on(app.locator(".verdict p"),.7,.6,.6);until(word("r3","maker")-1.6);h.on(legs.nth(0),.6,.5,.85);until(word("r3","Fifty")-.5);h.on(legs.nth(3),.7,.5,.85)
            until(word("r4","open")-.45);h.click(main_,.6);why=app.locator(".why");why.first.wait_for();lic=why.filter(has_text="licence").first
            until(word("r4","This")-.2);h.on(lic,.6,.35,.7);until(word("r4","licence")-.5);h.on(lic,.4,.45,.35)
            until(word("r5","click")-.5);h.click(app.locator(".drawer .ask"),.5);time.sleep(.4);h.on(app.locator(".letter textarea"),.7,.6,.4)
            until(S("f1")-.35);h.click(app.locator(".drawer .close"),.5);time.sleep(.25);until(S("f1")+.75);h.click(app.locator(".paper").first,.6,.5,.4);t=app.locator(".test");t.first.wait_for()
            until(word("f1","tests")-.5);h.on(t.nth(0),.5,.45,.5);until(S("f2")-.15);h.on(t.nth(1),.45,.45,.45);until(word("f2","goes")-.3);h.on(t.nth(1),.35,.2,.85)
            until(S("f3")-.15);h.on(t.nth(2),.5,.45,.45);until(word("f3","changes",2)-.3);h.on(t.nth(2),.35,.2,.85);until(S("f4"));h.on(app.locator(".mark.on"),.8,.9,1.6);until(word("f4","guess")-.7);h.on(app.locator(".stamp"),.6,.5,.5)
            until(S("c1")-.5);h.click(app.locator("#nav button").first,.45);row=app.locator(".recent-row",has_text="Good delivery");row.wait_for();until(S("c1")+.45);h.click(row,.5,.3);app.wait_for_selector(".result.green .road")
            until(word("c1","drum")-.1);h.on(app.locator(".stop").first,.6,.5,.3);until(word("c1","factory")-.7);h.on(app.locator(".stop").last,.7,.5,.3);until(word("c1","link")-.35);h.on(app.locator(".leg").first,.4,.5,.45);until(word("c1","lab")-.5);h.on(app.locator(".verdict p"),.6,.6,.6)
            until(S("n1")-.2);res.bring_to_front();res.evaluate("()=>cue('n1')");h.on(res.locator("#n1"),.7,.55,.75);until(S("n2")-.1);res.evaluate("()=>cue('n2')");h.on(res.locator("#n2"),.7,.55,.75)
            until(S("e1")-.1);res.evaluate("()=>cue('e')");h.go(1500,930,.8);until(C["e2"]["end"]+1.3)
            (D/"take.json").write_text(json.dumps({"dialog":[round(seen,2),round(gone,2)],"dialog_rect":r,"crop":[x0,y0,w,hh],"shift":round(shift[0],2),"read_seconds":round(ready-started,1),"result_at":round(ready,2),"r1":S("r1")}))
            print("on time" if ready<S("r1")+1.1 else "LATE")
            late=[x for x in log if x[1]<-.35];print("cues more than 0.35 s late:",late)
            if cap:cap.stdin.write(b"q");cap.stdin.flush();close(cap)
            b.close()
    finally:
        if cap and cap.poll() is None:cap.kill()
        if chrome:subprocess.run(["taskkill","/PID",str(chrome.pid),"/T","/F"],capture_output=True)
        server.terminate();time.sleep(1);shutil.rmtree(tmp,ignore_errors=True)
    print("DONE")
if __name__=="__main__":main("--dry" in sys.argv)
