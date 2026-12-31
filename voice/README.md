# WayFarer Nigerian voices (Yorùbá, Hausa, Igbo, Nigerian English)

Phones have no built-in voice for Yoruba, Hausa or Igbo. WayFarer trains its own small offline voices:

**YarnGPT2** (big, natural, slow: Apache-2.0) → generates speech → **Piper** voice (small, fast, runs on the phone)

YarnGPT2 is too slow to speak live on a phone, so it is used once, as a "teacher". The Piper voice it produces is about 60 MB, runs faster than real time in the browser, and says anything offline: alerts, stair guidance, signs and room numbers. Until a voice is installed, WayFarer speaks English in those languages, so safety alerts are never silent.

## Before you train: native-speaker review (required)

The Yoruba, Hausa and Igbo phrases in `web/js/phrases_ng.js` are **drafts written by an AI**. Ask a native speaker for each language to check `voice/REVIEW_<lang>.md`, safety phrases first. Fix `phrases_ng.js`, then run `node voice/export_phrases.mjs` again. A voice trained on wrong text will say the wrong thing perfectly.

## Steps (Google Colab, GPU runtime)

```bash
# 0. Get the repo
git clone https://github.com/Schwoz17/WayFarer-AI.git && cd WayFarer-AI

# 1. Sentences: every app phrase (x3) + general sentences for natural rhythm
node voice/export_phrases.mjs
python voice/build_corpus.py yo --extra my_yoruba_sentences.txt --max 4000

# 2. YarnGPT2 speaks them (about 1-3 hours on a T4 for 4,000 sentences; resumable)
git clone https://github.com/saheedniyi02/yarngpt.git && pip install -q outetts uroman ./yarngpt
wget -q https://huggingface.co/novateur/WavTokenizer-large-speech-75token/resolve/main/wavtokenizer_large_speech_320_24k.ckpt
wget -q https://raw.githubusercontent.com/saheedniyi02/yarngpt/main/wavtokenizer_mediumdata_frame75_3s_nq1_code4096_dim512_kmeans200_attn.yaml
python voice/generate_yarngpt.py yo --speaker yoruba_male2

# 3. Listen back with speech recognition; drop takes that don't say the text
python voice/filter_asr.py yo --max-cer 0.25

# 4. Piper dataset (22.05 kHz, trimmed, levelled)
python voice/prepare_piper.py yo

# 5. Fine-tune Piper from an English checkpoint, export, add test vectors
bash voice/train_piper.sh yo          # EPOCHS=1000 bash ... for a quicker first try
```

Then upload `voice/out/yo/model.onnx` and `model.onnx.json` (for example to a Hugging Face model repo) and add them to `web/voices/sources.json`:

```json
{ "yo": { "name": "WayFarer Yorùbá", "licence": "Apache-2.0 (YarnGPT2 data), Piper MIT",
          "model_url": "https://huggingface.co/<you>/wayfarer-voices/resolve/main/yo/model.onnx",
          "config_url": "https://huggingface.co/<you>/wayfarer-voices/resolve/main/yo/model.onnx.json" } }
```

The next deploy downloads it, and the app uses it when someone picks Yorùbá.

## How much data and time

- **Data:** start with 2-4 hours of kept audio per language (about 3,000-6,000 sentences). The app phrases are included three times, so they come out best.
- **Training:** fine-tuning on a Colab T4 takes several hours to a day for good quality. Listen to checkpoints as you go and stop when it sounds right. Colab sessions time out, so save checkpoints to Google Drive.
- **Check:** after loading, the app compares its text-to-ids conversion with 30 examples from training. If they don't match, the helper panel says "text check failed".

## Notes

- **Licences:** YarnGPT2 is Apache-2.0 and Piper is MIT. MMS (used only to check clips) is CC-BY-NC and is not shipped in the app. Use only text you are allowed to use for the general sentences.
- **Before release:** verify the Piper training flags and the base checkpoint URL in `train_piper.sh` against the Piper training guide, since newer Piper versions moved training to a different repo.
- **One voice per language** keeps it consistent. YarnGPT2 voice names are listed on its model card.
- **Other data sources:** real human recordings (for example BibleTTS for Yoruba and Hausa) could later replace or mix with YarnGPT2 speech. Check each dataset's licence first.
