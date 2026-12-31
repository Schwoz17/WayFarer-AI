// On-phone object detector: MediaPipe Tasks Vision, EfficientDet-Lite0 (COCO, Apache-2.0).
// Files are served from ./vendor and ./models (fetched once by scripts/fetch_web_assets.mjs)
// and cached by the service worker, so it runs with no internet.
import { CFG } from "./config.js";

export async function createDetector(base = new URL("..", import.meta.url).href) {
  const mp = await import(new URL("vendor/mediapipe/vision_bundle.mjs", base).href);
  const fileset = await mp.FilesetResolver.forVisionTasks(new URL("vendor/mediapipe/wasm", base).href);
  const opts = (delegate) => ({
    baseOptions: { modelAssetPath: new URL("models/efficientdet_lite0.tflite", base).href, delegate },
    runningMode: "VIDEO", scoreThreshold: CFG.DET_SCORE, maxResults: CFG.DET_MAX_RESULTS,
  });
  let det, delegate = "GPU";
  try { det = await mp.ObjectDetector.createFromOptions(fileset, opts("GPU")); }
  catch (e) { delegate = "CPU"; det = await mp.ObjectDetector.createFromOptions(fileset, opts("CPU")); }
  return {
    name: `EfficientDet-Lite0 (${delegate})`,
    detect(video, tMs) {
      const res = det.detectForVideo(video, tMs);
      return (res.detections || []).map((d) => {
        const b = d.boundingBox, c = d.categories[0];
        return { cls: c.categoryName, score: c.score, box: [b.originX, b.originY, b.originX + b.width, b.originY + b.height] };
      });
    },
  };
}

// Scripted 30 s loop of hazards, no models (?demo=1). Mirrors server FakeModels.
export function createDemoDetector(w = 640, h = 480) {
  const t0 = performance.now();
  return {
    name: "demo (scripted)",
    detect(_video, tMs) {
      const p = ((tMs - t0) / 1000) % 30;
      if (p >= 3 && p < 5.5) {      // person walking towards us from the left
        const s = 0.15 + 0.35 * ((p - 3) / 2.5);
        return [{ cls: "person", score: 0.9, box: [w * (0.25 - s / 3), h * (0.5 - s), w * (0.25 + s / 2), h * 0.95] }];
      }
      if (p >= 10 && p < 12) return [{ cls: "chair", score: 0.8, box: [w * 0.38, h * 0.35, w * 0.62, h * 0.98] }];
      if (p >= 17 && p < 18.5) return [{ cls: "backpack", score: 0.7, box: [w * 0.42, 0, w * 0.58, h * 0.22] }];
      if (p >= 23 && p < 25) {      // car approaching on the right
        const s = 0.10 + 0.25 * ((p - 23) / 2);
        return [{ cls: "car", score: 0.9, box: [w * (0.8 - s), h * (0.55 - s / 2), w * 0.98, h * (0.6 + s / 2)] }];
      }
      return [];
    },
  };
}
