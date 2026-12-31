"""Speak every sentence with YarnGPT2 (Apache-2.0), one fixed voice per language.

Run in Colab with a GPU (T4 is fine):
    !git clone https://github.com/saheedniyi02/yarngpt.git && pip install -q outetts uroman ./yarngpt
    !wget -q https://huggingface.co/novateur/WavTokenizer-large-speech-75token/resolve/main/wavtokenizer_large_speech_320_24k.ckpt
    !wget -q https://raw.githubusercontent.com/saheedniyi02/yarngpt/main/wavtokenizer_mediumdata_frame75_3s_nq1_code4096_dim512_kmeans200_attn.yaml
    !python voice/generate_yarngpt.py yo --speaker yoruba_male2

Writes voice/data/<lang>/yarn/<id>.wav (24 kHz) and yarn.csv (id|text). Resumable: skips done ids.
Clips that are far too long or short for their text (YarnGPT sometimes rambles or cuts off) are dropped.
"""
import argparse, csv, hashlib
from pathlib import Path

LANG = {"yo": "yoruba", "ha": "hausa", "ig": "igbo", "en": "english"}
DEFAULT_SPEAKER = {"yo": "yoruba_male2", "ha": "hausa_female1", "ig": "igbo_female2", "en": "idera"}
HERE = Path(__file__).parent

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lang")
    ap.add_argument("--speaker")
    ap.add_argument("--model", default="saheedniyi/YarnGPT2")
    ap.add_argument("--wav-config", default="wavtokenizer_mediumdata_frame75_3s_nq1_code4096_dim512_kmeans200_attn.yaml")
    ap.add_argument("--wav-ckpt", default="wavtokenizer_large_speech_320_24k.ckpt")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    import torch, torchaudio
    from transformers import AutoModelForCausalLM
    try:
        from yarngpt.audiotokenizer import AudioTokenizerV2 as Tok
    except ImportError:
        from yarngpt.audiotokenizer import AudioTokenizer as Tok
    tok = Tok(a.model, a.wav_ckpt, a.wav_config)
    model = AutoModelForCausalLM.from_pretrained(a.model, torch_dtype="auto").to(tok.device)
    speaker = a.speaker or DEFAULT_SPEAKER[a.lang]

    d = HERE / "data" / a.lang
    out = d / "yarn"; out.mkdir(parents=True, exist_ok=True)
    sentences = [s for s in (d / "sentences.txt").read_text(encoding="utf8").splitlines() if s.strip()]
    if a.limit: sentences = sentences[: a.limit]
    meta_path = d / "yarn.csv"
    done = {}
    if meta_path.exists():
        for row in csv.reader(meta_path.open(encoding="utf8"), delimiter="|"): done[row[0]] = row[1]
    meta = meta_path.open("a", encoding="utf8", newline="")
    w = csv.writer(meta, delimiter="|")
    kept = dropped = 0
    for i, text in enumerate(sentences):
        # repeated app phrases get different ids (and different takes): more variety
        uid = f"{a.lang}_{i:05d}_{hashlib.md5(text.encode()).hexdigest()[:6]}"
        if uid in done: continue
        prompt = tok.create_prompt(text, lang=LANG[a.lang], speaker_name=speaker)
        ids = tok.tokenize_prompt(prompt)
        with torch.no_grad():
            gen = model.generate(input_ids=ids, temperature=0.1, repetition_penalty=1.1, max_length=4000)
        audio = tok.get_audio(tok.get_codes(gen)).float().cpu()
        if audio.dim() == 1: audio = audio.unsqueeze(0)
        secs, chars = audio.shape[-1] / 24000, max(1, len(text))
        if not (0.03 <= secs / chars <= 0.20):        # rambling or cut-off take
            dropped += 1; continue
        torchaudio.save(str(out / f"{uid}.wav"), audio, 24000)
        w.writerow([uid, text]); meta.flush(); kept += 1
        if kept % 50 == 0: print(f"{kept} kept, {dropped} dropped ({i + 1}/{len(sentences)})")
    print(f"done: {kept} kept, {dropped} dropped")

if __name__ == "__main__":
    main()
