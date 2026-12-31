"""Listen back to every YarnGPT clip and drop the ones that do not say the text.

    python voice/filter_asr.py yo --max-cer 0.25

Uses a speech recogniser that knows the language (default: facebook/mms-1b-all, adapter per language).
MMS is CC-BY-NC: it is only used here as a checking tool and is never shipped in the app.
Writes voice/data/<lang>/filtered.csv (id|text) and a report of what was dropped.
"""
import argparse, csv, unicodedata
from pathlib import Path

MMS = {"yo": "yor", "ha": "hau", "ig": "ibo", "en": "eng"}
HERE = Path(__file__).parent

def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")   # ASR often drops tone marks: compare without them
    return "".join(c for c in s if c.isalnum() or c == " ").split()

def cer(ref, hyp):
    r, h = " ".join(norm(ref)), " ".join(norm(hyp))
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / max(1, len(r))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lang")
    ap.add_argument("--model", default="facebook/mms-1b-all")
    ap.add_argument("--max-cer", type=float, default=0.25)
    a = ap.parse_args()
    import torch, torchaudio
    from transformers import AutoProcessor, Wav2Vec2ForCTC
    proc = AutoProcessor.from_pretrained(a.model, target_lang=MMS[a.lang])
    model = Wav2Vec2ForCTC.from_pretrained(a.model, target_lang=MMS[a.lang], ignore_mismatched_sizes=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"; model.to(dev)
    d = HERE / "data" / a.lang
    rows = list(csv.reader((d / "yarn.csv").open(encoding="utf8"), delimiter="|"))
    keep, report = [], []
    for uid, text in rows:
        wav, sr = torchaudio.load(str(d / "yarn" / f"{uid}.wav"))
        wav = torchaudio.functional.resample(wav.mean(0), sr, 16000)
        inp = proc(wav.numpy(), sampling_rate=16000, return_tensors="pt").to(dev)
        with torch.no_grad():
            ids = model(**inp).logits.argmax(-1)[0]
        hyp = proc.decode(ids)
        e = cer(text, hyp)
        (keep if e <= a.max_cer else report).append((uid, text, hyp, e))
    with (d / "filtered.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, delimiter="|")
        for uid, text, _, _ in keep: w.writerow([uid, text])
    with (d / "asr_report.tsv").open("w", encoding="utf8") as f:
        f.write("id\tcer\ttext\theard\n")
        for uid, text, hyp, e in sorted(report, key=lambda r: -r[3]): f.write(f"{uid}\t{e:.2f}\t{text}\t{hyp}\n")
    print(f"kept {len(keep)} / {len(rows)}; dropped {len(report)} (see asr_report.tsv)")

if __name__ == "__main__":
    main()
