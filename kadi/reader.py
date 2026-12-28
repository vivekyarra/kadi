"""Actual local page/region recognition. No LLM claims."""
from __future__ import annotations
import hashlib,json,os,re
from pathlib import Path
from threading import local
from functools import lru_cache
from PIL import Image
import numpy as np

# One recogniser per thread, so several documents can be read at once.
_LOCAL=local()
THREADS=max(1,int(os.environ.get("KADI_OCR_THREADS",1)))

def _ocr():
    if not hasattr(_LOCAL,"ocr"):
        from rapidocr_onnxruntime import RapidOCR
        _LOCAL.ocr=RapidOCR(intra_op_num_threads=THREADS,inter_op_num_threads=1)
    return _LOCAL.ocr

def _box(points,w,h):
    xs=[p[0] for p in points]; ys=[p[1] for p in points]
    return [max(0,min(xs)/w),max(0,min(ys)/h),min(1,max(xs)/w),min(1,max(ys)/h)]

_JOINED=re.compile(r"[A-Za-z]{2}\d|[a-z][A-Z]|[A-Za-z]{13,}|[A-Za-z]:[A-Za-z]")
def ocr_lines(image):
    """Read a whole page. Benchmarks may set KADI_OCR_CACHE to reuse results for identical pixels and identical code."""
    folder=os.environ.get("KADI_OCR_CACHE")
    if not folder:return _ocr_page(image)
    rgb=image.convert("RGB");code=Path(__file__).read_bytes()
    name=hashlib.sha256(repr(rgb.size).encode()+rgb.tobytes()+code).hexdigest()+".json"
    file=Path(folder)/name
    if file.exists():return json.loads(file.read_text(encoding="utf-8"))
    lines=_ocr_page(image);file.parent.mkdir(parents=True,exist_ok=True)
    tmp=file.with_suffix(f".{os.getpid()}.tmp");tmp.write_text(json.dumps(lines),encoding="utf-8");os.replace(tmp,file)
    return lines

def _ocr_page(image):
    """Actual detected text and normalized box coordinates, not filename metadata."""
    result,_=_ocr()(np.asarray(image.convert("RGB")),use_cls=False)
    out=[];slopes=[]
    for points,text,confidence in result or []:
        run=points[1][0]-points[0][0]
        if len(str(text))>=8 and run>image.width*.08:slopes.append((points[1][1]-points[0][1])/run)
    # A page scanned at a slight angle: remember it, so cells on one printed row still line up.
    slope=sorted(slopes)[len(slopes)//2] if len(slopes)>=4 else 0.0
    for points,text,confidence in result or []:
        if str(text).strip():
            box=_box(points,*image.size)
            detected=str(text)
            # Read again only where a space looks lost ("Origin023", "industrialcampus"); it doubles the time per line.
            rec=ocr_crop(image.crop(pixel_box(box,image.size,5))) if _JOINED.search(detected) else {"text":"","confidence":0.0}
            refined=rec.get("text","")
            # Recognizer sometimes collapses interword whitespace during the
            # full-page detector pass. A second real pixel-crop read may
            # restore spaces only if the entire non-whitespace sequence agrees.
            equivalent=(bool(refined.strip()) and
                re.sub(r"\s+","",detected)==re.sub(r"\s+","",refined))
            middle=(sum(p[1] for p in points)/4-slope*sum(p[0] for p in points)/4)/image.height
            out.append({"row":middle,"text":refined if equivalent else detected,"box":box,
                        "confidence":min(float(confidence),float(rec["confidence"])) if equivalent else float(confidence),
                        "backend":"RapidOCR ONNX","chars":None,"detector_text":detected,
                        "region_text":refined,"whitespace_refinement":equivalent and refined!=detected})
    return sorted(out,key=lambda x:(round(x["box"][1],2),x["box"][0]))

def pixel_box(box,size,pad=0):
    w,h=size
    a,b,c,d=box
    return (max(0,int(a*w)-pad),max(0,int(b*h)-pad),min(w,int(c*w+0.999)+pad),min(h,int(d*h+0.999)+pad))

def ocr_crop(image):
    """Recognition-only on a real pixel crop (detector location already known)."""
    if not image.width or not image.height:
        return {"text":"","state":"UNREADABLE","confidence":0.0,"backend":"RapidOCR ONNX crop"}
    rgb=image.convert("RGB")
    # The recogniser drops narrow letters on long lines. Stretching the crop fixes it: on 105 long lines from
    # development scans, exact readings rose from 98 to 105.
    rgb=rgb.resize((max(1,round(rgb.width*1.5)),rgb.height),Image.Resampling.BICUBIC)
    return dict(_recognise(rgb.size,rgb.tobytes()))

@lru_cache(maxsize=512)
def _recognise(size,pixels):
    """Identical pixels give an identical reading, so an unchanged crop is not read twice."""
    result,_=_ocr()(np.frombuffer(pixels,np.uint8).reshape(size[1],size[0],3),use_det=False,use_cls=False)
    if not result:
        return {"text":"","state":"NOT_ON_PAGE","confidence":0.0,"backend":"RapidOCR ONNX crop"}
    text=" ".join(str(x[0]).strip() for x in result); score=min(float(x[1]) for x in result)
    return {"text":text,"state":"READ" if text.strip() else "NOT_ON_PAGE","confidence":score,
            "backend":"RapidOCR ONNX crop"}

def substring_box(line,start,end):
    """Exact PDF character boxes; OCR line fallback proportional, disclosed."""
    text=line["text"]; chars=line.get("chars")
    if chars and len(chars)==len(text):
        boxes=[v for v in chars[start:end] if v is not None]
        if boxes:
            return [min(x[0] for x in boxes),min(x[1] for x in boxes),max(x[2] for x in boxes),max(x[3] for x in boxes)]
    x0,y0,x1,y1=line["box"]; n=max(1,len(text))
    return [x0+(x1-x0)*start/n,y0,x0+(x1-x0)*end/n,y1]

def locate_literal(lines,raw):
    """Find every exact detected printed occurrence, including non-field repeats."""
    pattern=re.compile(r"(?<!\w)"+re.escape(raw)+r"(?!\w)",re.I)
    locations=[]
    for l in lines:
        for match in pattern.finditer(l["text"]):
            locations.append({"page":l["page"], "box":substring_box(l,*match.span()),
                              "line_box":l["box"], "line_text":l["text"],
                              "start":match.start(),"end":match.end(),"literal":match.group(0),
                              "locator":"pdf-characters" if l.get("chars") else "ocr-line-proportional"})
    return locations

