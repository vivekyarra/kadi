# HackerEarth form: copy each part into its box

## Title
Kadi: the certificate was real. Was the drum?

## Description
**A genuine certificate can travel with the wrong drum.**

Medicine ingredients pass through traders who may open, split and repack a drum on the way to the factory. In the 2025 Coldrif cough syrup case, Reuters reported that a sealed 215 kg drum was repacked by a fragrance firm, and 50 kg reached the syrup maker unsealed. At least 24 children died. How the contamination happened is not established, but the gaps in the paper trail were visible.

**Kadi (कड़ी, a link in a chain) reads the whole delivery packet and names the hand-off that broke.** It rebuilds the route from maker to factory out of certificates, invoices, delivery notes, licences, repack records and drum labels. Then it answers HOLD, NEEDS A PERSON, or CHAIN COMPLETE: now do the lab test. It never says "safe".

**Did the AI read it, or guess it?** Kadi Proof hides each deciding value and asks again. Then it changes the value and asks again. A reader that is really looking loses the answer, then follows the change. If it does not, a person checks.

**Patram reads, plain code decides.** Patram 1.5 reads every field on a page in one call and must say NOT_ON_PAGE or UNREADABLE instead of guessing. Fifteen rules in ordinary code make every decision.

**Results**
- 40 scanned, held-out packets read by the local OCR reader: 0 of 20 broken packets passed as complete, 0 of 20 clean packets wrongly held, 7 of 20 clean packets sent to a person.
- 41 real public certificates: 128 of 153 printed values read exactly, 83 of 83 absent values correctly not invented. (Local OCR reader, after fixes made on these same documents. First contact: 74 of 153.)
- Rules alone, with perfect readings: 500 of 500 planted breaks found.
- The Patram benchmark had not finished when this was written. The notebook and its method are in the repository.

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

The app uses a local OCR reader unless you connect Patram. To run Patram, import notebooks/bharatgen.ipynb into Kaggle with GPU T4 x2, internet on and your own HF_TOKEN secret, then Run All.

To rebuild every result table: python submission/make.py
To run the tests: python -m pytest -q

## Additional File
Upload `submission/Kadi_writeup.pdf`.
