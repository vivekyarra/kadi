"""Export the public demo: the real interface, replaying results saved from a real run. No server, no uploads.

    python submission/site.py          writes site/ (index.html, saved results, page images)
"""
import io,json,os,re,shutil,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from PIL import Image
ROOT=Path(__file__).resolve().parents[1];SITE=ROOT/"site";PORT=8139;URL=f"http://127.0.0.1:{PORT}"
DEMOS=("four_firms","complete","broken")
def get(p):return urllib.request.urlopen(URL+p,timeout=30).read()
def api(p,body=None):
    r=urllib.request.Request(URL+p,data=None if body is None else json.dumps(body).encode(),headers={"content-type":"application/json"});return json.load(urllib.request.urlopen(r,timeout=30))
SHIM='''// Replays results saved from a real run of Kadi. Nothing is computed or uploaded here.
const SAVED="This online copy replays saved results. To check your own files, run Kadi on your computer: the steps are in the repository.";
const START={},SPEED=3;
const realFetch=window.fetch.bind(window);
window.fetch=async(u,o={})=>{u=String(u);if(!u.startsWith("/api/"))return realFetch(u,o);
 const reply=(v,s=200)=>new Response(JSON.stringify(v),{status:s,headers:{"Content-Type":"application/json"}}),p=u.slice(5),m=(o.method||"GET").toUpperCase();
 if(m==="POST"&&p.startsWith("demo/")){const id=p.slice(5);START[id]=performance.now();return reply({job_id:id,delivery_id:ONLINE.ids[id]})}
 if(p.startsWith("jobs/")){const id=p.slice(5),r=ONLINE.runs[id],t=(performance.now()-(START[id]??=performance.now()))/1000*SPEED;let f=[];for(const [at,v] of r.frames)if(at<=t)f=v;const over=t>=r.end;if(over)delete START[id];return reply({job_id:id,delivery_id:ONLINE.ids[id],status:over?"complete":"running",files:over?r.frames.at(-1)[1]:f})}
 if(m!=="GET")return reply({detail:SAVED},409);
 if(p==="deliveries")return reply({deliveries:ONLINE.list});if(p==="demo")return reply({demos:ONLINE.demos});if(p==="config")return reply(ONLINE.config);if(p==="health")return reply({status:"ok"});
 if(p.startsWith("deliveries/"))return realFetch("data/"+p.split("/")[1]+".json");
 if(p==="network/tenants")return reply({result:[]});return reply({detail:SAVED},409)};
document.addEventListener("click",e=>{const a=e.target.closest&&e.target.closest("a[href^='/api/']");if(!a)return;e.preventDefault();const m=a.getAttribute("href").match(/documents\\/([^/]+)\\/original/);if(m&&ONLINE.originals[m[1]])window.open("data/original/"+ONLINE.originals[m[1]],"_blank");else alert(SAVED)},true);
'''
def main():
    tmp=Path(tempfile.mkdtemp(prefix="kadi_site_"));env={**os.environ,"KADI_STORAGE":str(tmp),"KADI_PORT":str(PORT),"KADI_READER":"ocr"}
    s=subprocess.Popen([sys.executable,"-W","ignore","-m","kadi"],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if SITE.exists():shutil.rmtree(SITE)
    (SITE/"data/original").mkdir(parents=True);(SITE/"data/img").mkdir();(SITE/"data/small").mkdir()
    try:
        for _ in range(80):
            try:api("/api/health");break
            except OSError:time.sleep(.5)
        ids={};originals={};runs={}
        for d in DEMOS:
            j=api("/api/demo/"+d,{})
            t0=time.time();frames=[];last=None
            while True:
                st=api("/api/jobs/"+j["job_id"]);fs=[{k:f.get(k) for k in("name","state","type")} for f in st.get("files") or []]
                if fs!=last:frames.append([round(time.time()-t0,2),fs]);last=fs
                if st["status"] in("complete","failed"):break
                time.sleep(.15)
            runs[d]={"frames":frames,"end":round(time.time()-t0,2)}
            (SITE/"data/page"/d).mkdir(parents=True)
            for i in range(len(last)):(SITE/"data/page"/d/f"{i}.jpg").write_bytes(get(f"/api/jobs/{j['job_id']}/page/{i}"))
            assert st["status"]=="complete",st
            v=api("/api/deliveries/"+j["delivery_id"]);ids[d]=v["id"];print(d,v["result"]["status"],flush=True)
            for doc in v["packet"]["documents"]:
                ext=Path(doc["filename"]).suffix;name=doc["id"]+ext;(SITE/"data/original"/name).write_bytes(get(doc["original_url"]));originals[doc["id"]]=name;(SITE/"data/small"/(doc["id"]+".jpg")).write_bytes(get(f"/api/deliveries/{v['id']}/documents/{doc['id']}/small"))
            text=json.dumps(v)
            for u in sorted(set(re.findall(r"/api/deliveries/\w+/artifacts/[\w.]+",text))):
                im=Image.open(io.BytesIO(get(u))).convert("RGB")
                if im.width>1100:im=im.resize((1100,round(im.height*1100/im.width)))
                n=u.rsplit("/",1)[1].split(".")[0]+".jpg";im.save(SITE/"data/img"/n,quality=72,optimize=True);text=text.replace(u,"data/img/"+n)
            (SITE/"data"/(v["id"]+".json")).write_text(text,encoding="utf-8")
        info={"runs":runs,"ids":ids,"originals":originals,"list":[x for x in api("/api/deliveries")["deliveries"]],"demos":[d for d in api("/api/demo")["demos"] if d["id"] in DEMOS],"config":api("/api/config")}
    finally:
        s.terminate();s.wait(10);shutil.rmtree(tmp,ignore_errors=True)
    for f in ("app.js","check.js","proof.js","network.js","product.js","styles.css","product.css","icon.svg"):shutil.copy(ROOT/"web"/f,SITE/f)
    a=(SITE/"app.js").read_text(encoding="utf-8");a=re.sub(r"if\('serviceWorker'in navigator\)navigator\.serviceWorker\.register\('/sw\.js'\)\.catch\(\(\)=>\{\}\)","",a);(SITE/"app.js").write_text(a,encoding="utf-8")
    p=(SITE/"proof.js").read_text(encoding="utf-8")+"\nartifactUrl=v=>typeof v==='string'&&v.startsWith('data/')?v:null;\n";(SITE/"proof.js").write_text(p,encoding="utf-8")
    q=(SITE/"product.js").read_text(encoding="utf-8")
    import re as _r
    q=_r.sub(r"'/api/deliveries/'\+d\.id\+'/documents/'\+encodeURIComponent\(docId\((\w+)\)\)\+'/small'",r"'data/small/'+docId(\1)+'.jpg'",q).replace("'/api/jobs/'+job.job_id+'/page/'+i","'data/page/'+job.job_id+'/'+i+'.jpg'")
    assert "/small'" not in q.replace("data/small/","") and "'/page/'" not in q;(SITE/"product.js").write_text(q,encoding="utf-8")
    (SITE/"replay.js").write_text("const ONLINE="+json.dumps(info)+";\n"+SHIM,encoding="utf-8")
    h=(ROOT/"web/index.html").read_text(encoding="utf-8").replace('href="/web/','href="').replace('src="/web/','src="');h=re.sub(r'<link rel="manifest"[^>]*>',"",h)
    h=h.replace('<script defer src="app.js">','<script src="replay.js"></script><script defer src="app.js">')
    h=re.sub(r"(<body[^>]*>)",r'\1<div style="background:#d9ec83;color:#163b35;padding:10px 18px;font:600 14px/1.4 system-ui;text-align:center">Online demo: saved from a real run on fictional papers, shown at 3× speed. For your own files, <a href="https://github.com/vivekyarra/kadi#run-it">run Kadi on your computer</a>. <a href="kadi_demo.mp4">Watch the video</a></div>',h,count=1)
    (SITE/"index.html").write_text(h,encoding="utf-8");(SITE/".nojekyll").write_text("")
    v=ROOT/"submission/kadi_demo.mp4"
    if v.exists():shutil.copy(v,SITE/"kadi_demo.mp4")
    print("site",round(sum(f.stat().st_size for f in SITE.rglob("*") if f.is_file())/1e6,1),"MB")
if __name__=="__main__":main()
