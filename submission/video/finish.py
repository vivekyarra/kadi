"""Join the voice and the take. The picture is not cut or sped up; only private folder names in the file window are blurred."""
import json,re,subprocess
from pathlib import Path
D=Path(__file__).parent;T=json.loads((D/"take.json").read_text());C={c["key"]:c for c in json.loads((D/"cues.json").read_text(encoding="utf-8"))["cues"]}
# the opening page is black until the first word, so the first lit frame is time zero
e=subprocess.run(["ffmpeg","-hide_banner","-t","12","-i",str(D/"take_good.mkv"),"-vf","crop=1200:500:300:300,blackdetect=d=0.2:pix_th=0.06","-an","-f","null","-"],capture_output=True,text=True).stderr
t0=float(re.findall(r"black_end:([\d.]+)",e)[0]);print("first frame at",t0)
cut=C["r1"]["start"]-.17;gap=T.get("shift",0);end=t0+C["e2"]["end"]+gap+1.2;a,b=(x+t0 for x in T["dialog"])
v=f"[0:v]split[m][c];[c]crop=236:716:0:168,boxblur=9:3[p];[m][p]overlay=0:168:enable='between(t,{a-.07:.2f},{b-.47:.2f})',trim={t0:.3f}:{end:.3f},setpts=PTS-STARTPTS,fade=t=out:st={end-t0-.45:.2f}:d=0.45,format=yuv420p[v]"
s=f"[1:a]asplit[x][y];[x]atrim=0:{cut:.3f}[h];[y]atrim={cut:.3f},asetpts=PTS-STARTPTS[u];aevalsrc=0:d={max(gap,.001):.3f}:s=48000[z];[h][z][u]concat=n=3:v=0:a=1,apad=pad_dur=2[a]"
out=D.parent/"kadi_demo_base.mp4"  # patram_insert.py adds the Patram part
subprocess.run(["ffmpeg","-y","-v","error","-i",str(D/"take_good.mkv"),"-i",str(D/"voice.wav"),"-filter_complex",v+";"+s,"-map","[v]","-map","[a]","-t",f"{end-t0:.3f}","-c:v","libx264","-preset","medium","-crf","19","-r","30","-c:a","aac","-b:a","192k","-movflags","+faststart",str(out)],check=True)
print(out.name,round(end-t0,1),"s",out.stat().st_size//1024,"KB, voice waited",gap,"s")
