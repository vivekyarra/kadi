"""One continuous narration, with the start time of every line taken from the voice itself."""
import asyncio,json,os,re,sys
from pathlib import Path
D=Path(__file__).parent;PY=os.environ.get("TTS_PYTHON",sys.executable);WORDS={20:"Twenty",40:"forty"}
def lines():
    r=json.loads((D.parents[1]/"results/scans_ocr.json").read_text(encoding="utf-8"))["summary"];b=r["broken_marked_complete"]
    assert b["count"]==0,"the script says no broken delivery passed; the results disagree"
    return [(k,t.format(packets=WORDS[r["packets"]],broken=WORDS[b["n"]])) for k,t in json.loads((D/"script.json").read_text(encoding="utf-8"))]
GAP=0.27      # longest silence inside a line, in seconds
LINE_GAP=0.36  # and between lines
def tighten(audio,words,ends):
    """Cut long silences and move the word times with them, so the voice runs on like one take."""
    import subprocess
    import numpy as np
    raw=subprocess.run(["ffmpeg","-v","error","-i","pipe:0","-f","s16le","-ac","1","-ar","48000","pipe:1"],input=audio,capture_output=True,check=True).stdout
    x=np.frombuffer(raw,np.int16).astype(np.float32);sr=48000;out=[];new=[];cursor=max(0,words[0][0]-0.04);length=0.0
    for i,(s,e,w) in enumerate(words):
        new.append((s-cursor+length,e-cursor+length,w))
        if i+1<len(words):
            gap=words[i+1][0]-e;keep=LINE_GAP if i in ends else GAP
            if gap>keep:
                out.append(x[int(cursor*sr):int((e+keep*0.6)*sr)]);length+=e+keep*0.6-cursor;cursor=words[i+1][0]-keep*0.4
    out.append(x[int(cursor*sr):]);fade=int(.004*sr)
    for c in out:
        if len(c)>2*fade:c=c.copy()
    y=[]
    for c in out:
        c=c.copy();n=min(fade,len(c)//2);c[:n]*=np.linspace(0,1,n);c[-n:]*=np.linspace(1,0,n);y.append(c)
    y=np.concatenate(y)
    subprocess.run(["ffmpeg","-v","error","-y","-f","s16le","-ac","1","-ar","48000","-i","pipe:0","-af","loudnorm=I=-15:TP=-1.5:LRA=7","-ar","48000",str(D/"voice.wav")],input=y.astype(np.int16).tobytes(),check=True)
    return new
async def fetch(voice,rate):
    import edge_tts
    text=" ".join(t for _,t in lines());audio=b"";words=[]
    async for c in edge_tts.Communicate(text,voice,rate=rate,boundary="WordBoundary").stream():
        if c["type"]=="audio":audio+=c["data"]
        elif c["type"]=="WordBoundary":words.append((c["offset"]/1e7,(c["offset"]+c["duration"])/1e7,c["text"]))
    (D/"raw.mp3").write_bytes(audio);(D/"raw.json").write_text(json.dumps(words))
def main(voice="en-US-AndrewNeural",rate="+3%"):
    import subprocess
    subprocess.run([PY,__file__,"fetch",voice,rate],check=True)
    L=lines();audio=(D/"raw.mp3").read_bytes();words=[tuple(w) for w in json.loads((D/"raw.json").read_text())]
    flat=lambda s:re.sub(r"\W","",s).casefold()
    total=0;marks=[];ends=set()
    for _,t in L:total+=len(flat(t));marks.append(total)
    n=0
    for i,(_,_,w) in enumerate(words):
        n+=len(flat(w))
        if n in marks:ends.add(i)
    words=tighten(audio,words,ends)
    stream="";at=[]
    for s,e,w in words:
        for _ in flat(w):at.append((s,e))
        stream+=flat(w)
    pos=0;cues=[]
    for k,t in L:
        f=flat(t);i=stream.find(f,pos);assert i>=0,(k,t,stream[pos:pos+60]);cues.append({"key":k,"start":round(at[i][0],3),"end":round(at[i+len(f)-1][1],3),"text":t});pos=i+len(f)
    (D/"cues.json").write_text(json.dumps({"voice":voice,"cues":cues,"words":[[round(s,3),w] for s,_,w in words]},indent=0),encoding="utf-8")
    for c in cues:print(f"{c['start']:6.2f} {c['end']:6.2f}  {c['text']}")
if __name__=="__main__":
    if sys.argv[1:2]==["fetch"]:asyncio.run(fetch(*sys.argv[2:]))
    else:main()
