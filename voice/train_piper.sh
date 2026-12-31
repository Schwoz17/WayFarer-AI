#!/usr/bin/env bash
# Fine-tune a Piper voice on the YarnGPT2 dataset (Colab GPU). Usage: bash voice/train_piper.sh yo
# Character ("text") phonemes: no pronunciation dictionary needed, tone marks are learned as symbols.
# Starts from an English medium checkpoint, which needs far less data and time than from scratch.
# Check the flags against the Piper training guide if a newer Piper changed them.
set -euo pipefail
LANG_CODE="${1:?language code, e.g. yo}"
D="voice/data/${LANG_CODE}"
EPOCHS="${EPOCHS:-2000}"     # stop earlier if it already sounds good (listen to checkpoints)

if [ ! -d piper ]; then
  git clone --depth 1 https://github.com/rhasspy/piper.git
  apt-get -qq install -y espeak-ng >/dev/null
  pip install -q -e piper/src/python
  (cd piper/src/python && bash build_monotonic_align.sh)
fi
if [ ! -f base.ckpt ]; then
  # English (US) lessac medium checkpoint from the official Piper checkpoints dataset
  wget -q -O base.ckpt "https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/en/en_US/lessac/medium/epoch%3D2164-step%3D1355540.ckpt"
fi

python3 -m piper_train.preprocess \
  --language "${LANG_CODE}" --input-dir "${D}/piper_dataset" --output-dir "${D}/piper_train" \
  --dataset-format ljspeech --single-speaker --sample-rate 22050 --phoneme-type text

python3 -m piper_train \
  --dataset-dir "${D}/piper_train" --accelerator gpu --devices 1 --batch-size 24 \
  --validation-split 0.0 --num-test-examples 0 --max_epochs "${EPOCHS}" \
  --resume_from_checkpoint base.ckpt --checkpoint-epochs 1 --precision 32 --quality medium

CKPT=$(ls -t "${D}"/piper_train/lightning_logs/version_*/checkpoints/*.ckpt | head -1)
python3 voice/finish_voice.py "${LANG_CODE}" "${CKPT}"
