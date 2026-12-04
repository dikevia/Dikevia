// Local, browser-side embedding generation. The user's question is never sent to the model host.
import { env, pipeline } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.7.2";

env.allowLocalModels = false;
// Some WebViews expose no CacheStorage. Transformers.js treats forcing the
// absent API as a fatal model-loading error.
env.useBrowserCache = typeof globalThis.caches !== "undefined";
if (env.backends?.onnx?.wasm) {
  env.backends.onnx.wasm.numThreads = 1;
  // Already in a dedicated worker: avoid a nested blob proxy worker under CSP.
  env.backends.onnx.wasm.proxy = false;
}

const MODEL_ID = "Xenova/paraphrase-multilingual-MiniLM-L12-v2";
const SEGMENT_CHARS = 500;
const SEGMENT_OVERLAP = 60;
let extractorPromise = null;

function getExtractor(progressCallback = undefined) {
  if (!extractorPromise) {
    extractorPromise = pipeline("feature-extraction", MODEL_ID, {
      dtype: "q8", device: "wasm", progress_callback: progressCallback,
    })
      .catch(error => {
        extractorPromise = null;
        throw error;
      });
  }
  return extractorPromise;
}

function initializationErrorCode(error) {
  const message = String(error?.message || error || "");
  if (/webassembly|\bwasm\b|no available backend/i.test(message)) return "WASM_INITIALIZATION";
  const download = /fetch|network|HTTP|locate file|could not load|download|404|403/i.test(message);
  if (/tokenizer|sentencepiece|unigram/i.test(message)) {
    return download ? "TOKENIZER_DOWNLOAD" : "TOKENIZER_INITIALIZATION";
  }
  if (/\.onnx\b/i.test(message) && download) return "MODEL_DOWNLOAD";
  if (download) return "ASSET_DOWNLOAD";
  if (/onnx|session/i.test(message)) return "ONNX_INITIALIZATION";
  return "MODEL_INITIALIZATION_FAILED";
}

function splitForEmbedding(value) {
  const text = String(value || "").normalize("NFC").trim();
  if (!text) return [];
  const segments = [];
  let start = 0;
  while (start < text.length) {
    let end = Math.min(text.length, start + SEGMENT_CHARS);
    if (end < text.length) {
      const midpoint = start + Math.floor(SEGMENT_CHARS / 2);
      const newline = text.lastIndexOf("\n", end - 1);
      const sentence = text.lastIndexOf(". ", end - 1);
      const boundary = Math.max(newline >= midpoint ? newline : -1, sentence >= midpoint ? sentence : -1);
      if (boundary > start) end = boundary + 1;
    }
    const piece = text.slice(start, end).replace(/\s+/gu, " ").trim();
    if (piece) segments.push(piece);
    if (end >= text.length) break;
    start = Math.max(start + 1, end - SEGMENT_OVERLAP);
  }
  return segments;
}

function normalizedMean(vectors) {
  if (!vectors.length) throw new Error("Aucun segment vectorisé.");
  const dimensions = vectors[0].length;
  if (dimensions !== 384 || vectors.some(vector => vector.length !== dimensions)) {
    throw new Error("Dimensions incohérentes entre les segments.");
  }
  const mean = Array.from({ length: dimensions }, (_, index) =>
    vectors.reduce((sum, vector) => sum + vector[index], 0) / vectors.length
  );
  const norm = Math.sqrt(mean.reduce((sum, value) => sum + value * value, 0));
  if (!Number.isFinite(norm) || norm === 0 || mean.some(value => !Number.isFinite(value))) {
    throw new Error("Le modèle a produit un vecteur invalide.");
  }
  return mean.map(value => value / norm);
}

self.onmessage = async (event) => {
  const { id, text, warmup } = event.data || {};
  if (warmup === true) {
    if (typeof WebAssembly !== "object") {
      self.postMessage({ type: "initialization_failed", code: "WASM_UNAVAILABLE" });
      return;
    }
    let stage = "initialize";
    try {
      const bytesByFile = new Map();
      let lastProgressAt = 0;
      const extractor = await getExtractor(progress => {
        if (progress?.status !== "progress" || !Number.isFinite(progress.loaded)) return;
        const file = progress.file || "";
        if (progress.loaded <= (bytesByFile.get(file) || 0)) return;
        bytesByFile.set(file, progress.loaded);
        const now = Date.now();
        if (now - lastProgressAt < 500) return;
        lastProgressAt = now;
        self.postMessage({ type: "warmup_progress" });
      });
      // Use synthetic text only; readiness requires a real WASM inference.
      stage = "infer";
      self.postMessage({ type: "warmup_progress" });
      const output = await extractor("Initialisation du moteur sémantique.", { pooling: "mean", normalize: false });
      stage = "validate";
      normalizedMean([Array.from(output.data, Number)]);
      self.postMessage({ type: "ready" });
    } catch (error) {
      const code = stage === "initialize" ? initializationErrorCode(error)
        : stage === "infer" ? "WARMUP_INFERENCE" : "WARMUP_INVALID_VECTOR";
      self.postMessage({ type: "initialization_failed", code });
    }
    return;
  }
  if (!Number.isInteger(id) || typeof text !== "string" || !text.trim()) {
    self.postMessage({ id, error: "Requête d'embedding invalide." });
    return;
  }
  try {
    const extractor = await getExtractor();
    const segments = splitForEmbedding(text.slice(0, 5000));
    const vectors = [];
    for (const segment of segments) {
      // FastEmbed uses mean pooling without per-segment normalization for this model.
      // Normalize only after aggregating all segments, matching the corpus pipeline.
      const output = await extractor(segment, { pooling: "mean", normalize: false });
      vectors.push(Array.from(output.data, Number));
    }
    const embedding = normalizedMean(vectors);
    if (embedding.some(value => !Number.isFinite(value))) {
      throw new Error("Le modèle n'a pas produit un vecteur valide.");
    }
    self.postMessage({ id, embedding });
  } catch (error) {
    self.postMessage({
      id,
      error: String(error?.message || error || "Erreur du modèle local."),
    });
  }
};
