"""Fields whose values come from a short list of real words.

A dropped letter ("recept") still means one listed word, so the ink check compares words, not letters.
Numbers, batches, seals, dates and firm names are never treated this way.
"""
from __future__ import annotations
import re
from difflib import SequenceMatcher

LISTS={
 "permitted_activity":["manufacture","manufacturing","sale","sell","receipt","receive","purchase","distribution","wholesale","import","export","storage","repack","repacking","testing"],
 "product":["propylene glycol","glycerin","glycerine","glycerol","sorbitol","sorbitol solution","ethylene glycol","diethylene glycol","polyethylene glycol"],
 "seal_state":["intact","sealed","unbroken","broken","unsealed","opened","damaged","missing"],
 "licence_type":["drug","food","wholesale","import","manufacturing"],
}
def _flat(s):return re.sub(r"[\W_]+","",str(s)).casefold()

def meaning(key,text):
    """The listed words this text stands for, or None if any part is not clearly one listed word."""
    known=LISTS.get(key)
    if not known:return None
    out=[]
    for part in re.split(r"[,;/]",str(text)):
        t=_flat(part)
        if not t:continue
        score=sorted(((SequenceMatcher(None,t,_flat(w)).ratio(),w) for w in known),reverse=True)
        best,word=score[0];rival=score[1][0]
        if _flat(word)!=t and (best<0.8 or best-rival<0.08 or abs(len(t)-len(_flat(word)))>2):return None
        out.append(word)
    return tuple(out) or None

def exact(key,text):
    m=meaning(key,text)
    return m if m and [_flat(p) for p in re.split(r"[,;/]",str(text)) if _flat(p)]==[_flat(w) for w in m] else None

def other(key,text):
    """A different real value of similar length, for the swap test."""
    m=exact(key,text)
    if not m:return None
    used=set(m);out=[]
    for w in m:
        # Skip near-twins such as sale/sell, which a reader could confuse for reasons unrelated to looking.
        c=[x for x in LISTS[key] if x not in used and all(SequenceMatcher(None,_flat(x),_flat(u)).ratio()<0.7 for u in used)]
        if not c:return None
        n=min(c,key=lambda x:(abs(len(x)-len(w)),x));used.add(n);out.append(n)
    return ",".join(out)
