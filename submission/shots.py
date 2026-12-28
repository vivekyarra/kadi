"""Pictures for the slides and the form, taken from the running app."""
import os,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1];O=ROOT/"submission/shots";U="http://127.0.0.1:8161"
s=subprocess.Popen([sys.executable,"-W","ignore","-m","kadi"],cwd=ROOT,env={**os.environ,"KADI_STORAGE":tempfile.mkdtemp(),"KADI_PORT":"8161"},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:urllib.request.urlopen(U+"/api/health");break
        except OSError:time.sleep(.5)
    with sync_playwright() as p:
        b=p.chromium.launch();g=b.new_context(viewport={"width":1440,"height":780},device_scale_factor=1.5,service_workers="block").new_page();g.goto(U)
        g.wait_for_selector(".drop input",state="attached");g.set_input_files(".drop input",[str(x) for x in sorted((ROOT/"data/demo/four_firms").glob("*.p[dn][fg]"))])
        g.wait_for_function("()=>document.querySelectorAll('.tile.done').length>=6",timeout=90000);g.screenshot(path=O/"1-reading.png")
        g.wait_for_selector(".result",timeout=90000);time.sleep(4);g.screenshot(path=O/"2-broken-link.png")
        g.click(".leg.main");time.sleep(1.2);g.screenshot(path=O/"3-reasons.png");g.keyboard.press("Escape")
        g.locator(".paper",has_text="Certificate").first.click();g.wait_for_selector(".test");time.sleep(1.6);g.screenshot(path=O/"4-proof.png");b.close()
finally:s.terminate()
print([x.name for x in O.iterdir()])
