from kadi.words import meaning,exact,other
def test_dropped_letter_is_the_same_word():
    assert meaning("permitted_activity","manfacture,sale,recept")==("manufacture","sale","receipt")
    assert meaning("product","propylene glyol")==("propylene glycol",)
def test_dangerous_neighbours_stay_apart():
    assert meaning("seal_state","unsealed")==("unsealed",) and meaning("seal_state","sealed")==("sealed",)
    assert meaning("seal_state","not intact") is None
    assert meaning("product","ethylene glycol")!=meaning("product","diethylene glycol")!=meaning("product","propylene glycol")
def test_unknown_words_and_other_fields_get_no_leniency():
    assert meaning("permitted_activity","blending") is None and meaning("batch","FX-1") is None and meaning("deg","0.02") is None
def test_swap_uses_a_clearly_different_real_word():
    for k,v in (("permitted_activity","manufacture,sale,receipt"),("product","propylene glycol"),("seal_state","intact")):
        o=other(k,v);assert exact(k,o) and not set(exact(k,o))&set(exact(k,v))
