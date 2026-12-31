"""Turn the checked clips into a Piper training set (LJSpeech layout, 22.05 kHz mono).

    python voice/prepare_piper.py yo      -> voice/data/yo/piper_dataset/{wav/*.wav, metadata.csv}

Trims silence at both ends and evens out loudness so the voice is steady.
"""
import argparse, csv
from pathlib import Path

HERE = Path(__file__).parent

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lang")
    ap.add_argument("--rate", type=int, default=22050)
    a = ap.parse_args()
    import torch, torchaudio
    d = HERE / "data" / a.lang
    src = d / ("filtered.csv" if (d / "filtered.csv").exists() else "yarn.csv")
    out = d / "piper_dataset"; (out / "wav").mkdir(parents=True, exist_ok=True)
    n = secs = 0
    with (out / "metadata.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.writer(f, delimiter="|")
        for uid, text in csv.reader(src.open(encoding="utf8"), delimiter="|"):
            wav, sr = torchaudio.load(str(d / "yarn" / f"{uid}.wav"))
            wav = torchaudio.functional.resample(wav.mean(0, keepdim=True), sr, a.rate)
            wav = torchaudio.functional.vad(wav, a.rate)                                   # trim front
            wav = torchaudio.functional.vad(wav.flip(-1), a.rate).flip(-1)                 # trim end
            if wav.shape[-1] < a.rate * 0.4: continue
            wav = wav / (wav.abs().max() + 1e-6) * 0.9
            torchaudio.save(str(out / "wav" / f"{uid}.wav"), wav, a.rate, bits_per_sample=16, encoding="PCM_S")
            w.writerow([uid, text]); n += 1; secs += wav.shape[-1] / a.rate
    print(f"{n} clips, {secs / 3600:.2f} hours -> {out}")

if __name__ == "__main__":
    main()
