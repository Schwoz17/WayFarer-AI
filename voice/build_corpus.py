"""Build the sentence list for one language: every app phrase, plus general sentences.

    python voice/build_corpus.py yo --extra my_yoruba_text.txt --max 4000

General sentences give the voice natural rhythm; any plain-text file with one sentence per line
works (use openly licensed text, e.g. Wikipedia in that language, or text you wrote).
App phrases are repeated 3 times so the safety phrases are spoken best.
"""
import argparse, random, re, unicodedata
from pathlib import Path

HERE = Path(__file__).parent

def clean(s):
    s = unicodedata.normalize("NFC", s).strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\[\]{}<>#*_|~^\"“”]", "", s)
    return s

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lang")
    ap.add_argument("--extra", nargs="*", default=[])
    ap.add_argument("--max", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    d = HERE / "data" / a.lang
    app = [clean(x) for x in (d / "app_phrases.txt").read_text(encoding="utf8").splitlines() if x.strip()]
    general = []
    for f in a.extra:
        for line in Path(f).read_text(encoding="utf8").splitlines():
            for s in re.split(r"(?<=[.!?])\s+", clean(line)):
                n = len(s.split())
                if 3 <= n <= 22 and not re.search(r"https?://|\d{5,}", s):
                    general.append(s if s[-1] in ".!?" else s + ".")
    general = list(dict.fromkeys(general))
    random.Random(a.seed).shuffle(general)
    general = general[: max(0, a.max - 3 * len(app))]
    out = app * 3 + general
    (d / "sentences.txt").write_text("\n".join(out) + "\n", encoding="utf8")
    print(f"{a.lang}: {len(app)} app phrases x3 + {len(general)} general = {len(out)} sentences")

if __name__ == "__main__":
    main()
