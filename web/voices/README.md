# WayFarer voices

Trained voices are listed in `manifest.json`, for example:

```json
{
  "yo": { "name": "WayFarer Yorùbá (YarnGPT2-distilled)", "model": "voices/yo/model.onnx",
          "config": "voices/yo/model.onnx.json", "licence": "Apache-2.0 (YarnGPT2 data)" }
}
```

The model files are large, so they are not kept in git. `scripts/fetch_web_assets.mjs` downloads
them from the URLs in `voices/sources.json` at deploy time. See `voice/README.md` for how to train one.
