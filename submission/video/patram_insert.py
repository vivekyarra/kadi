"""Add the Patram part to the finished video: a cropped piece of the real Kaggle recording, slowed so it can be read."""
import subprocess,sys
from pathlib import Path
import numpy as np
D=Path(__file__).parent;SRC=D.parent/"kadi_demo_base.mp4";OUT=D.parent/"kadi_demo.mp4";W,H,TOP=1920,1018,130
def run(*a):subprocess.run(["ffmpeg","-y","-v","error",*map(str,a)],check=True)
def length(p):return float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(p)],capture_output=True,text=True).stdout)
# the closing card is the first dark frame after the results
raw=subprocess.run(["ffmpeg","-v","error","-ss","96","-t","6","-i",str(SRC),"-vf","crop=1600:700:160:200,scale=8:8,format=gray","-f","rawvideo","-"],capture_output=True).stdout
g=np.frombuffer(raw,np.uint8).reshape(-1,64).mean(1);cut=96+int(np.argmax(g<150))/30;print("closing card at",round(cut,2))
F="fontfile='C\\:/Windows/Fonts/segoeuib.ttf'";R="fontfile='C\\:/Windows/Fonts/segoeui.ttf'"
def head(big,small):return f"drawbox=0:0:{W}:{TOP}:0x163b35:fill,drawtext={F}:text='{big}':x=60:y=26:fontsize=46:fontcolor=0xd9ec83,drawtext={R}:text='{small}':x=62:y=86:fontsize=25:fontcolor=0xe6eee9"
a,b=length(D/"patram_1.mp3")+.25,length(D/"patram_2.mp3")+.35;n=length(D/"patram_read.mp4");bw,bh=W,H-TOP
f=(f"[1:v]setpts=PTS*{a/n:.4f},fps=30,scale={bw}:-2,crop={bw}:{bh}:0:0,pad={W}:{H}:0:{TOP}:0x163b35,{head('Patram 1.5 by BharatGen','Real recording. Patram reads a public certificate on a GPU.')},trim=0:{a:.3f},setsar=1,format=yuv420p[p1];"
   f"[2:v]scale={bw}:-2,crop={bw}:{bh}:0:0,drawbox=20:258:1555:155:0x246455:7,pad={W}:{H}:0:{TOP}:0x163b35,{head('We hide the number. Patram does not guess.','First line, number visible. Second line, number hidden.')},trim=0:{b:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p[p2];"
   f"[0:v]split=2[x][y];[x]trim=0:{cut:.3f},setpts=PTS-STARTPTS,drawtext={R}:text='Both scores here use the on-device reader in Kadi.':x=135:y=880:fontsize=24:fontcolor=0x60716c:enable='gte(t,91.6)',setsar=1,format=yuv420p[v1];"
   f"[y]trim={cut:.3f},setpts=PTS-STARTPTS,drawtext={F}:text='Built on Patram 1.5 by BharatGen':x=(w-tw)/2:y=905:fontsize=36:fontcolor=0xd9ec83:enable='lt(t,6.8)',setsar=1,format=yuv420p[v2];"
   f"[3:a]aresample=48000,loudnorm=I=-15:TP=-1.5:LRA=7,aresample=48000,aformat=channel_layouts=mono,apad,atrim=0:{a:.3f}[a1];[4:a]aresample=48000,loudnorm=I=-15:TP=-1.5:LRA=7,aresample=48000,aformat=channel_layouts=mono,apad,atrim=0:{b:.3f}[a2];"
   f"[0:a]asplit=2[s][t];[s]atrim=0:{cut:.3f}[b1];[t]atrim={cut:.3f},asetpts=PTS-STARTPTS[b2];[v1][b1][p1][a1][p2][a2][v2][b2]concat=n=4:v=1:a=1[v][a]")
run("-i",SRC,"-i",D/"patram_read.mp4","-loop","1","-framerate","30","-t",f"{b:.3f}","-i",D/"patram_hidden.png","-i",D/"patram_1.mp3","-i",D/"patram_2.mp3","-filter_complex",f,"-map","[v]","-map","[a]","-c:v","libx264","-preset","medium","-crf","19","-r","30","-c:a","aac","-b:a","192k","-movflags","+faststart",OUT)
print(OUT.name,round(length(OUT),1),"s",OUT.stat().st_size//1024,"KB; Patram part",round(cut,1),"to",round(cut+a+b,1))
