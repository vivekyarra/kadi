"""Build the Colab version of the Patram run: one T4, so the model is loaded in 4-bit."""
import ast,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent));import build_notebook as b
def build(hours=0.6):
    n=b.build("full",hours)
    def swap(t,x,y):
        assert t.count(x)>=1,x;return t.replace(x,y)
    for c in n["cells"]:
        t="".join(c["source"])
        if t.startswith("# Kadi"):t="# Kadi (कड़ी): Patram 1.5 on Colab\nReads scanned delivery papers with Patram, then hides and changes each deciding value to see whether Patram notices. All documents are synthetic, except public certificates fetched from their publishers.\n\n**Before Run all:** Runtime > Change runtime type > **T4 GPU**. Key icon on the left > add `HF_TOKEN` > switch on **Notebook access**. One T4 holds Patram only in compressed form, so these are 4-bit results."
        t=t.replace("/kaggle/working","/content/out")
        if "from kaggle_secrets" in t:
            t='from google.colab import userdata\ntry:os.environ["HF_TOKEN"]=userdata.get("HF_TOKEN")  # never printed\nexcept Exception as e:raise SystemExit("Click the key icon on the left, add HF_TOKEN, switch on Notebook access, then run this cell again. ("+type(e).__name__+")")\n'+t[t.index("from huggingface_hub import HfApi"):]
        if "SOURCE=" in t:t=swap(t,"ROOT.mkdir(exist_ok=True)","ROOT.mkdir(parents=True,exist_ok=True)")
        if "def reader(dtype" in t:t=swap(swap(t,'def reader(dtype="float16")','def reader(dtype="int4")'),"dtype=dtype,",'dtype=dtype,device_map="cuda:0",')
        if "score=health" in t:t=swap(swap(swap(t,'"reading check at float16:"','"reading check at",patram.config.dtype'),'("bfloat16","int4")','("int8",)'),"# T4 has no native BF16; if half precision misbehaves, use slower emulated BF16, then 4-bit","# if 4-bit reads badly, try 8-bit")
        if "dict.fromkeys" in t:t=swap(t,'[MAIN,"int4"]','[MAIN,"int8"]')
        if c["cell_type"]=="code":ast.parse(t)
        c["source"]=t.splitlines(True)
    n["cells"].append(b.cell("code",'from google.colab import files\nfiles.download("/content/out/patram_results.zip")'))
    n["metadata"].update({"accelerator":"GPU","colab":{"gpuType":"T4","provenance":[]}})
    return n
if __name__=="__main__":
    n=build();p=Path(__file__).resolve().parents[1]/"notebooks/bharatgen_colab.ipynb";p.write_text(json.dumps(n,ensure_ascii=False,indent=1),encoding="utf-8");print(p.name,p.stat().st_size)
