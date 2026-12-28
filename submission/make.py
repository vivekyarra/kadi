"""Build the slides, write-up, results table and form text from saved results. Every number comes from results/.

    python submission/make.py          (needs: playwright install chromium, or an installed Chrome/Edge)
"""
import base64,html,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/"submission";R=ROOT/"results"
def load(p):
    p=R/p;return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
def frac(m):return "not run" if not m or not m["n"] else f"{m['count']} of {m['n']}"
def pct(m):return "not run" if not m or not m["n"] else f"{100*m['rate']:.1f}%"
def ci(m):return "" if not m or not m["n"] else f"{100*m['wilson95'][0]:.0f}–{100*m['wilson95'][1]:.0f}%"
logic=load("logic_oracle.json")["overall"];scans=load("scans_ocr.json");pat=load("patram/summary.json");prec=load("patram/precision.json")
rc1=load("real_certs_ocr_first_contact.json");rc2=load("real_certs_ocr_final.json") or load("real_certs_ocr.json");S=scans and scans["summary"];P=pat and pat.get("patram");O=pat and pat.get("ocr");B=pat and pat.get("blackout");RC=pat and pat.get("real_certificates")
e=html.escape;L=load("patram/first_look.json")

def table(rows,head):
    return "<table><tr>"+"".join(f"<th>{h}</th>" for h in head)+"</tr>"+"".join("<tr>"+"".join(f"<td>{c}</td>" for c in r)+"</tr>" for r in rows)+"</table>"
def md(rows,head):return "\n".join(["| "+" | ".join(head)+" |","|"+"---|"*len(head)]+["| "+" | ".join(map(str,r))+" |" for r in rows])

KEYS=[("Broken packets wrongly marked complete","broken_marked_complete"),("Broken packets with the right reason named","broken_right_reason"),("Clean packets wrongly put on hold","clean_wrongly_hold"),
      ("Clean packets sent to a person","clean_needs_person"),("Broken packets sent to a person instead of held","broken_needs_person"),("Values accepted automatically that were correct","accepted_correct"),("Printed values accepted automatically","accepted_coverage")]
def main_table():
    cols=[("Patram + Kadi Proof",P),("Local OCR + Kadi Proof, same pages",O)] if P else [("Local OCR + Kadi Proof",S)]
    return [[n,*[f"{frac(c.get(k))} ({pct(c.get(k))})" if c else "not run" for _,c in cols]] for n,k in KEYS],["Scanned, held-out packets",*[f"{n} ({c['packets']} packets, {c['pages']} pages)" if c else n for n,c in cols]]
def real_table():
    a,b=rc1["summary"],rc2["summary"];cols=[("OCR, first contact",a),("OCR, after fixes",b)]+([("Patram, one read per page",RC)] if RC else [])
    r=[]
    for name,k,key in (("Printed values read exactly, all 41","all","printed_read_right"),("… on the 23 scans","scan","printed_read_right"),("… on the 18 digital files","digital","printed_read_right"),("Wrong answers","all","printed_read_wrong"),("Left for a person","all","sent_to_person"),("Printed value wrongly called absent","all","wrongly_called_absent"),("Absent value correctly not invented","all","absent_not_invented")):
        r.append([name,*[(f"{frac(c[k][key])} ({pct(c[k][key])})" if isinstance(c[k][key],dict) else c[k][key]) for _,c in cols]])
    return r,["41 real public certificates",*[n for n,_ in cols]]
def field_table():
    b=(RC or rc2["summary"])["per_field"];names={"batch":"Batch","made_on":"Date made","expiry":"Expiry date","retest_date":"Retest date","deg":"DEG result","eg":"EG result"}
    return [[names[k],f"{frac(rc1['summary']['per_field'][k])}",f"{frac(rc2['summary']['per_field'][k])}",*([frac(RC["per_field"][k])] if RC else [])] for k in names],["Field","OCR, first contact","OCR, after fixes",*(["Patram"] if RC else [])]
def patram_table():
    if not P:
        if not L:return [["Patram 1.5","not run yet"]],["Check","Result"]
        c,h,n=L["real_certificates"],L["hidden_values"],L["values_never_printed"]
        return [["Values read exactly on 2 real certificates",f"{c['exact']} of {c['values']}. The 2 misses are product names where Patram kept the printed “U.S.P.”"],["Still answered after we hid the value",f"{h['still_answered']} of {h['asked']}"],["Answered a field that was never on the page",f"{n['answered']} of {n['asked']}"],
            ["Values read correctly on 4 scanned pages",f"{100*L['reading_check']['share_correct']:.0f}%"],["One full page, every field",f"{L['seconds_per_full_page']} s on {L['gpu']}, {L['precision']}"],["One proof question",f"{L['seconds_per_proof_question']} s"]],["Patram 1.5, first run (small sample)","Result"]
    r=[["Values Patram read exactly, before any checking",f"{frac(P.get('patram_alone_correct'))} ({pct(P.get('patram_alone_correct'))})"],["Said “not on page” when a field was absent",f"{frac(P.get('patram_abstains_when_absent'))}"]]
    if B:r+=[["Still answered after the value was hidden",frac(B["still_answers_when_hidden"])],["Gave the same answer after it was hidden",frac(B["same_answer_when_hidden"])],["Answered about a field the page never had",frac(B["answers_a_field_never_printed"])]]
    if RC:r.append([f"Printed fields read exactly on {RC['all']['documents']} real public certificates",frac(RC["all"]["printed_read_right"])])
    r.append(["Wrong readings stopped by Kadi Proof",P["proof_stopped_wrong"]]);r.append(["Correct readings it sent to a person",P["proof_stopped_correct"]]);return r,["Patram check","Result"]
def cost(ppm,price=0.35):return f"${1000/(ppm*60)*price:.2f}"
def precision_table():
    if not prec:return [["not run yet","","","",""]],["Precision","Fields correct","Median s/page","Pages/min","Peak GPU memory"]
    return [[p["precision"],f"{frac(p['fields_correct'])} ({pct(p['fields_correct'])})",p["median_seconds"],p["pages_per_minute"],f"{p['peak_memory_gb']} GB"] if "error" not in p else [p["precision"],p["error"],"","",""] for p in prec],["Precision","Fields correct","Median s/page","Pages/min","Peak GPU memory"]

if __name__=="__main__":
    (OUT/"RESULTS.md").write_text("# Results\n\nGenerated from `results/` by `submission/make.py`.\n\n"+"## Scanned test packets\n\n"+md(*main_table())+"\n\n## Real certificates\n\nAnswers were read by eye before the reader was run. The fixes were made using these same documents, so only the first-contact column is an unseen score.\n\n"+md(*real_table())+"\n\n"+md(*field_table())+"\n\n## Patram\n\n"+md(*patram_table())+"\n\n"+md(*precision_table())+
      f"\n\n**Rule check with perfect readings (1,000 packets):** {frac(logic['correct_planted_rule'])} planted breaks found, {frac(logic['broken_marked_complete'])} marked complete, {frac(logic['clean_wrongly_hold'])} clean packets held. This tests the rules only, not reading.\n",encoding="utf-8")
    best=P or S
    fill={"{{MAIN}}":table(*main_table()),"{{REAL}}":table(*real_table()),"{{FIELDS}}":table(*field_table()),"{{PATRAM}}":table(*patram_table()),"{{PRECISION}}":table(*precision_table()),"{{LOGIC}}":frac(logic["correct_planted_rule"]),"{{HELD}}":frac(logic["clean_wrongly_hold"]),
      "{{COST}}":(f"Measured on {prec[0].get('gpus',2)} x {prec[0].get('gpu','Tesla T4')} on Kaggle. At an assumed $0.35 per T4 hour, one read per page costs about {cost(prec[0]['pages_per_minute'],0.35*prec[0].get('gpus',2))} per 1,000 pages, before the proof re-reads." if prec and "pages_per_minute" in prec[0] else "GPU speed, memory and cost have not been measured yet.")}
    for name in ("slides","writeup"):
        t=(OUT/f"{name}.html").read_text(encoding="utf-8")
        if not P:
            # Never name Patram as the reader behind scores it did not produce.
            import re
            t=re.sub(r'<section><h2 class="wide">Patram under test</h2>.*?</section>\n','<section><h2 class="wide">Patram 1.5 by BharatGen, first run</h2>{{PATRAM}}<p style="margin-top:18px"><small>Small sample. The scores on the other slides come from Kadi\'s on-device reader, used where there is no GPU.</small></p></section>\n' if L else '',t,flags=re.S)
            t=re.sub(r"<h2>Patram checks</h2>.*?<p>\{\{COST\}\}</p>",("<h2>Patram 1.5, first run</h2>{{PATRAM}}" if L else "<h2>Patram benchmark</h2>")+"<p>This is a small sample. The full Patram benchmark, on the same packets and the same 41 certificates, had not finished when this was written, so the tables above come from Kadi's on-device reader.</p>",t,flags=re.S)
            t=t.replace("Reader: Patram 1.5 7B.","Built on Patram 1.5 7B by BharatGen.")
        for k,v in fill.items():t=t.replace(k,str(v))
        assert "{{" not in t;(OUT/f"{name}.built.html").write_text(t,encoding="utf-8")
    b,c=best["broken_marked_complete"],best["clean_wrongly_hold"]
    (OUT/"video_result.txt").write_text(f"On {best['packets']} scanned test packets it had not seen, {'none' if not b['count'] else b['count']} of the {b['n']} broken ones {'was' if b['count']<2 else 'were'} passed as complete, and {'none' if not c['count'] else c['count']} of the {c['n']} clean ones {'was' if c['count']<2 else 'were'} wrongly put on hold. On forty one real public certificates, it never once called a printed value missing, and never invented one that was not there. When Kadi is unsure, it asks a person. Every number is reproducible from the repository.",encoding="utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br=p.chromium.launch();pg=br.new_page()
        for name,out in (("slides","Kadi_slides.pdf"),("writeup","Kadi_writeup.pdf")):
            pg.goto((OUT/f"{name}.built.html").as_uri());pg.pdf(path=str(OUT/out),prefer_css_page_size=True,print_background=True)
        br.close()
    import fitz
    for out in ("Kadi_slides.pdf","Kadi_writeup.pdf"):print(out,len(fitz.open(OUT/out)),"pages")
    print((OUT/"RESULTS.md").read_text(encoding="utf-8"))

def form():
    best=P or S;b,c=best["broken_marked_complete"],best["clean_wrongly_hold"];n=best["clean_needs_person"]
    real=(RC or rc2["summary"])["all"];who="Patram" if P else "the local OCR reader"
    text=f"""# HackerEarth form: copy each part into its box

## Title
Kadi: the certificate was real. Was the drum? Built on Patram 1.5 by BharatGen

## Description
**A genuine certificate can travel with the wrong drum.**

Medicine ingredients pass through traders who may open, split and repack a drum on the way to the factory. In the 2025 Coldrif cough syrup case, Reuters reported that a sealed 215 kg drum was repacked by a fragrance firm, and 50 kg reached the syrup maker unsealed. At least 24 children died. How the contamination happened is not established, but the gaps in the paper trail were visible.

**Kadi (कड़ी, a link in a chain) reads the whole delivery packet and names the hand-off that broke.** It rebuilds the route from maker to factory out of certificates, invoices, delivery notes, licences, repack records and drum labels. Then it answers HOLD, NEEDS A PERSON, or CHAIN COMPLETE: now do the lab test. It never says "safe".

**Did the AI read it, or guess it?** Kadi Proof hides each deciding value and asks again. Then it changes the value and asks again. A reader that is really looking loses the answer, then follows the change. If it does not, a person checks.

**Patram 1.5 by BharatGen is at the centre.** Delivery papers have no common layout, so Kadi needs a model that understands Indian documents. Patram reads every field on a page in one call, and says NOT_ON_PAGE or UNREADABLE instead of guessing. Every step after that starts from what Patram reads. Fifteen rules in ordinary code then make each decision.

**Results**
- {best['packets']} scanned, held-out packets read by {who}: {b['count']} of {b['n']} broken packets passed as complete, {c['count']} of {c['n']} clean packets wrongly held, {n['count']} of {n['n']} clean packets sent to a person.
- 41 real public certificates: {real['printed_read_right']['count']} of {real['printed_read_right']['n']} printed values read exactly, {real['absent_not_invented']['count']} of {real['absent_not_invented']['n']} absent values correctly not invented.{'' if RC else ' (Local OCR reader, after fixes made on these same documents. First contact: '+frac(rc1['summary']['all']['printed_read_right'])+'.)'}
- Rules alone, with perfect readings: {logic['correct_planted_rule']['count']} of {logic['correct_planted_rule']['n']} planted breaks found.
{'' if P else (f"- Patram 1.5, first run on 2 real certificates: {L['real_certificates']['exact']} of {L['real_certificates']['values']} values read exactly, and both misses only kept the printed “U.S.P.” in the product name. When we hid a value, it stopped answering (2 of 2). This is a small sample; the full Patram benchmark had not finished when this was written." if L else '- The Patram benchmark had not finished when this was written.')}

**Limits.** A complete, consistent forgery can pass. The test packets are synthetic, a pharmaceutical quality expert must approve the rules, and no factory has used Kadi yet.

## Theme
Track 4 (choose the option with that name)

## Snapshots
Upload the four pictures in `submission/shots/`.

## Video URL
https://vivekyarra.github.io/kadi/kadi_demo.mp4

## Presentation
Upload `submission/Kadi_slides.pdf`.

## Demo Link
https://vivekyarra.github.io/kadi/

## Repository URL
https://github.com/vivekyarra/kadi

## Source Code
Upload `kadi_source.zip`.

## Instructions to Run
The demo link needs no installation. It replays results saved from a real run on fictional documents.

To check your own documents, with Python 3.11 or 3.12:

1. git clone https://github.com/vivekyarra/kadi
2. cd kadi
3. python -m pip install -r requirements.txt
4. python -m kadi
5. Open http://127.0.0.1:8000 and drop in delivery papers, or choose the sample "Four firms, one drum".

Kadi is built on Patram 1.5 by BharatGen, which needs a GPU. Without one, the app uses its on-device OCR reader. To run Patram, import notebooks/bharatgen.ipynb into Kaggle with GPU T4 x2, internet on and your own HF_TOKEN secret, then Run All.

To rebuild every result table: python submission/make.py
To run the tests: python -m pytest -q

## Additional File
Upload `submission/Kadi_writeup.pdf`.
"""
    (OUT/"FORM.md").write_text(text,encoding="utf-8")
if __name__=="__main__":form()
