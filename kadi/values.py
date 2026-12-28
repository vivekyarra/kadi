"""How written values are compared: dates, units, firm names, batches, grades.

Principle: formatting differences are ignored, doubtful matches go to a person,
and only a real contradiction is a contradiction.
"""
from __future__ import annotations
import calendar,re
from datetime import date,datetime

MONTHS={m.lower():i for i,m in enumerate(calendar.month_abbr) if m}
SUFFIX={"pvt","private","ltd","limited","llp","llc","inc","incorporated","corp","corporation","co","company","gmbh"}
KIND={**{n:"firm" for n in ("original_maker","issuer","seller","buyer","holder","firm")},
      **{n:"batch" for n in ("batch","source_batch","new_batch")},"product":"product","grade":"grade"}
GRADES=("USP","EP","BP","IP","JP","NF","FCC")
_GRADE=re.compile(r"(?<![A-Z])(U\.?S\.?P|E\.?P|B\.?P|I\.?P|J\.?P|N\.?F|F\.?C\.?C)(?![A-Z])\.?",re.I)

class Ambiguous(ValueError):pass

def parse_day(v,*,order="DMY",end=False):
    """Return (date, ambiguous). `end` resolves month-only dates to the month's last day."""
    x=re.sub(r"\s+"," ",str(v).strip())
    m=re.fullmatch(r"\d{8}",x)
    if m:
        for a,b,c,kind in ((x[:4],x[4:6],x[6:],"y"),(x[4:],x[:2],x[2:4],"mdy"),(x[4:],x[2:4],x[:2],"dmy")):
            if 1950<=int(a)<=2100:
                try:first=date(int(a),int(b),int(c))
                except ValueError:continue
                if kind=="y":return first,False
                # MMDDYYYY or DDMMYYYY: certain only when one reading is impossible.
                try:other=date(int(a),int(c),int(b))
                except ValueError:return first,False
                return (first if (kind=="dmy")==(order=="DMY") else other),first!=other
        raise ValueError("unrecognised date")
    m=re.fullmatch(r"([A-Za-z]{3,9})\.? ?(\d{1,2})(?:st|nd|rd|th)?[-., /]+(\d{4})",x)
    if m:return date(int(m[3]),_month(m[1]),int(m[2])),False
    if re.match(r"\d{4}-\d\d-\d\dT",x):return datetime.fromisoformat(x.replace("Z","+00:00")).date(),False
    m=re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})",x)
    if m:return date(*map(int,m.groups())),False
    m=re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[-/., ]+([A-Za-z]{3,9})\.?[-/., ]+(\d{4}|\d{2})",x)
    if m:return date(_year(m[3]),_month(m[2]),int(m[1])),False
    m=re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})",x)
    if m:return date(int(m[3]),_month(m[1]),int(m[2])),False
    m=re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})",x)
    if m:
        a,b,y=int(m[1]),int(m[2]),_year(m[3])
        if a>12:return date(y,b,a),False
        if b>12:return date(y,a,b),False
        return (date(y,b,a) if order=="DMY" else date(y,a,b)),a!=b
    m=re.fullmatch(r"([A-Za-z]{3,9})\.?[-/., ]+(\d{4})",x) or re.fullmatch(r"(\d{1,2})[-/](\d{4})",x)
    if m:
        mo=int(m[1]) if m[1].isdigit() else _month(m[1]);y=int(m[2])
        return date(y,mo,calendar.monthrange(y,mo)[1] if end else 1),False
    raise ValueError("unrecognised date")

def _year(s):return int(s)+(2000 if len(s)==2 else 0)
def _month(s):
    if s[:3].lower() not in MONTHS:raise ValueError("unrecognised month")
    return MONTHS[s[:3].lower()]

def _words(v):return re.findall(r"[^\W_]+",str(v).casefold().replace("&"," and "))
def grades(v):return {re.sub(r"\W","",m).upper() for m in _GRADE.findall(str(v))}

def identity(kind,v,synonyms=None):
    """(core, strict): same core and strict = same; same core only = probably the same, ask."""
    if kind=="firm":
        flat=re.sub(r"\b(?:[A-Za-z]\.){2,}[A-Za-z]?",lambda m:m.group(0).replace(".",""),str(v))
        words=_words(flat);core="".join(w for w in words if w not in SUFFIX) or "".join(words)
        return core,"".join(words)
    if kind=="batch":
        strict=re.sub(r"\s+","",str(v)).casefold()
        return re.sub(r"[\W_]+","",strict) or strict,strict
    if kind=="product":
        core="".join(_words(_GRADE.sub(" ",str(v)))) or "".join(_words(v))
        core=(synonyms or {}).get(core,core)
        return core,core
    if kind=="grade":
        g=grades(v)
        core="/".join(sorted(g)) if g else "".join(_words(v))
        return core,core
    raise KeyError(kind)
