from kadi.proof import _splits,_zoom_same,_fold,alternate
N=lambda s:_fold(s,False)
def test_label_splitting_needs_the_exact_value():
    assert "0.05" in _splits("DEG0.05","deg") and "kadi-0007-14" in _splits("NumbeKADI-0007-14","number")
    assert "0.02" not in _splits("DEG0.05","deg") and not _splits("Something else 0.05","deg")
def test_zoom_accepts_label_remnant_only():
    assert _zoom_same("r: FX-1","FX-1",N,False) and _zoom_same('": Asha 12',"Asha 12",N,False) and _zoom_same("：Asha12","Asha 12",N,False)
    for bad in ("=X-1","1FX-1","FX-11","r: FX-7","FX-7","2 FX-7"):assert not _zoom_same(bad,"FX-1",N,False)
def test_confusable_letters_only_forgiven_when_text_layer_is_exact():
    assert _fold("KADI-I1",True)==_fold("KADl-11",True) and _fold("I1",False)!=_fold("11",False)
def test_swap_never_equals_original_even_when_folded():
    for v in ("0.10","I1","2026-10-01","FX-0","B8","A"):
        assert _fold(alternate(v),True)!=_fold(v,True)
from kadi.proof import _agrees,_changed_to
X=lambda s:_fold(s,True)
def test_ink_check_on_exact_text_never_forgives_a_digit():
    assert _agrees("Fictional Oorigin 047","Fictional Origin 047",X,True)
    assert not _agrees("Fictional Origin 041","Fictional Origin 047",X,True) and not _agrees("0.01","0.10",X,True)
    assert not _agrees("Fictional Oorigin 047","Fictional Origin 047",N,False)
def test_swap_must_follow_the_new_value():
    assert _changed_to("aropylene glyco","Aropylene glycol","propylene glycol",X,True)
    assert not _changed_to("propylene glycol","Aropylene glycol","propylene glycol",X,True)
    assert not _changed_to("0.10","0.13","0.10",X,True)
def test_hidden_text_layer_is_not_grounded():
    """White text over a different printed number: the text layer says 0.02, the ink says 0.90."""
    import fitz
    from kadi.intake import ingest
    d=fitz.open();p=d.new_page(width=520,height=250);p.insert_text((25,35),"CERTIFICATE OF ANALYSIS",fontsize=20)
    im=fitz.open();q=im.new_page(width=300,height=40);q.insert_text((0,28),"DEG: 0.90",fontsize=22)
    p.insert_text((25,85),"DEG: 0.02",fontsize=22,render_mode=3);p.insert_image(fitz.Rect(25,57,325,97),pixmap=q.get_pixmap(dpi=200))
    f=ingest(d.tobytes(),filename="h.pdf")["fields"]["deg"]
    assert not (f["state"]=="READ" and f["proof"]=="GROUNDED" and f["value"]==0.02)
