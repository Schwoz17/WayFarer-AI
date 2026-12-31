"""Export a trained voice for the phone and add test vectors.

    python voice/finish_voice.py yo path/to/checkpoint.ckpt
-> voice/out/yo/model.onnx + model.onnx.json

model.onnx.json gets "wf_tests": 30 (text, ids) pairs from the training data, so the app can check
that it turns text into ids exactly as training did (web/js/piper.js verifyVoice).
"""
import json, subprocess, sys
from pathlib import Path

HERE = Path(__file__).parent

def main():
    lang, ckpt = sys.argv[1], sys.argv[2]
    d = HERE / "data" / lang / "piper_train"
    out = HERE / "out" / lang; out.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "piper_train.export_onnx", ckpt, str(out / "model.onnx")], check=True)
    cfg = json.loads((d / "config.json").read_text(encoding="utf8"))
    tests = []
    with (d / "dataset.jsonl").open(encoding="utf8") as f:
        for line in f:
            u = json.loads(line)
            tests.append({"text": u["text"], "ids": u["phoneme_ids"]})
            if len(tests) >= 30: break
    cfg["wf_tests"], cfg["wf_casing"] = tests, "lower"
    cfg["wf_source"] = "Distilled from YarnGPT2 (saheedniyi/YarnGPT2, Apache-2.0) speech; Piper (MIT)"
    (out / "model.onnx.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf8")
    size = (out / "model.onnx").stat().st_size / 1e6
    print(f"wrote {out}/model.onnx ({size:.0f} MB) and model.onnx.json with {len(tests)} test vectors")
    print("Next: upload both files (e.g. to a Hugging Face model repo) and add the URLs to web/voices/sources.json")

if __name__ == "__main__":
    main()
