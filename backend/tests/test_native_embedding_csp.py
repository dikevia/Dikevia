"""The Android embedding page must permit its worker's pinned module import."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


class _ContentSecurityPolicy(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.directives: dict[str, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag != "meta" or attributes.get("http-equiv") != "Content-Security-Policy":
            return
        for item in (attributes.get("content") or "").split(";"):
            tokens = item.split()
            if tokens:
                self.directives[tokens[0]] = tokens[1:]


def test_native_embedding_csp_allows_only_the_pinned_remote_worker_module():
    policy = _ContentSecurityPolicy()
    policy.feed((FRONTEND / "native-embedding.html").read_text(encoding="utf-8"))
    worker = (FRONTEND / "legal-embedding-worker.js").read_text(encoding="utf-8")
    imports = re.findall(r'^import .* from "(https://[^"]+)";$', worker, re.MULTILINE)
    assert len(imports) == 1
    assert re.fullmatch(
        r"https://cdn\.jsdelivr\.net/npm/@huggingface/transformers@\d+\.\d+\.\d+",
        imports[0],
    )
    assert set(policy.directives["worker-src"]) == {"'self'", imports[0]}
    assert policy.directives["default-src"] == ["'none'"]
    assert "https://us.aws.cdn.hf.co" in policy.directives["connect-src"]


def test_embedding_worker_uses_single_thread_wasm_and_real_warmup():
    worker = (FRONTEND / "legal-embedding-worker.js").read_text(encoding="utf-8")
    assert 'device: "wasm"' in worker
    assert "env.backends.onnx.wasm.numThreads = 1" in worker
    assert "env.backends.onnx.wasm.proxy = false" in worker
    warmup = worker.split("if (warmup === true)", 1)[1].split("if (!Number.isInteger(id)", 1)[0]
    assert warmup.index("await extractor(") < warmup.index('type: "ready"')
    assert warmup.index("normalizedMean(") < warmup.index('type: "ready"')


def test_native_worker_retry_and_stale_events():
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the worker lifecycle simulation")
    html = (FRONTEND / "native-embedding.html").read_text(encoding="utf-8")
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    harness = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const code = fs.readFileSync(0, "utf8");
function scenario() {
  const workers = [], timers = new Map(), events = [];
  let timerId = 0;
  class Worker {
    constructor(url, options) { this.messages = []; workers.push(this); }
    postMessage(message) { this.messages.push(message); }
    terminate() { this.terminated = true; }
  }
  const window = { addEventListener: (type, callback) => { window.onCsp = callback; }, AndroidEmbedding: {
    onReady: () => events.push("ready"),
    onRuntimeError: reason => events.push(reason),
    onResult: (id, payload) => events.push([id, JSON.parse(payload)])
  }};
  vm.runInNewContext(code, {Worker, window,
    setTimeout: (callback, delay) => {const id = ++timerId; timers.set(id, {callback, delay}); return id;},
    clearTimeout: id => timers.delete(id)
  });
  const fire = delay => {
    const entry = [...timers.entries()].find(([, v]) => v.delay === delay);
    assert.ok(entry, "expected timer");
    timers.delete(entry[0]); entry[1].callback();
  };
  const timer = delay => [...timers.entries()].find(([, v]) => v.delay === delay)?.[0];
  return {workers, events, fire, timer, window};
}
{
  const {workers, events, fire, window} = scenario();
  assert.equal(workers.length, 1);
  assert.throws(() => window.generateDikeviaEmbedding(1, "test"));
  workers[0].onmessage({data: {type:"initialization_failed"}});
  assert.equal(workers[0].terminated, true);
  assert.equal(events.length, 0);
  fire(750);
  assert.equal(workers.length, 2);
  workers[0].onerror({});
  assert.equal(events.length, 0);
  workers[1].onmessage({data: {type:"ready"}});
  assert.deepEqual(events, ["ready"]);
  window.generateDikeviaEmbedding(7, "test");
  assert.equal(workers[1].messages.at(-1).id, 7);
  workers[1].onmessage({data:{id:7,embedding:[1]}});
  assert.equal(events[1][0], "7");
}
{
  const {workers, events, fire} = scenario();
  fire(45000);
  assert.equal(workers.length, 1);
  assert.equal(workers[0].terminated, true);
  assert.deepEqual(events, ["WARMUP_TIMEOUT"]);
}
{
  const {workers, events, fire, timer} = scenario();
  const idle = timer(45000), deadline = timer(180000);
  workers[0].onmessage({data: {type:"warmup_progress"}});
  assert.notEqual(timer(45000), idle);
  assert.equal(timer(180000), deadline);
  assert.equal(workers[0].terminated, undefined);
  fire(180000);
  assert.equal(workers.length, 1);
  assert.equal(workers[0].terminated, true);
  assert.deepEqual(events, ["WARMUP_TIMEOUT"]);
}
{
  const {workers, events, fire} = scenario();
  workers[0].onmessage({data: {type:"initialization_failed",code:"TOKENIZER_DOWNLOAD"}});
  fire(750);
  workers[1].onmessage({data: {type:"initialization_failed",code:"TOKENIZER_DOWNLOAD"}});
  assert.deepEqual(events, ["TOKENIZER_DOWNLOAD"]);
}
{
  const {workers, events, fire, window} = scenario();
  workers[0].onerror({});
  fire(750);
  window.onCsp({effectiveDirective:"connect-src"});
  workers[1].onerror({});
  assert.deepEqual(events, ["CSP_BLOCKED"]);
}
"""
    result = subprocess.run([node, "-e", harness], input=script, text=True,
                            capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_worker_reports_initialization_failure_by_stage_and_accepts_missing_cache():
    import shutil
    import subprocess
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the worker initialization test")
    worker = (FRONTEND / "legal-embedding-worker.js").read_text(encoding="utf-8").splitlines()
    worker = "\n".join(line for line in worker if not line.startswith("import "))
    harness = """
const assert = require("node:assert/strict");
const vm = require("node:vm");
const code = require("node:fs").readFileSync(0, "utf8");
async function run(pipeline, WebAssembly) {
  const events = [];
  const env = {useBrowserCache:true, backends: {onnx: {wasm: {}}}};
  const self = {postMessage: value => events.push(value)};
  vm.runInNewContext(code, {self,env,pipeline,WebAssembly});
  assert.equal(env.useBrowserCache, false);
  await self.onmessage({data:{warmup:true}});
  return events.at(-1);
}
(async () => {
  const good = async () => async () => ({data:[1,...Array(383).fill(0)]});
  const bad = async (reason) => { throw new Error(reason); };
  assert.equal((await run(good, {})).type, "ready");
  assert.equal((await run(good, undefined)).code, "WASM_UNAVAILABLE");
  assert.equal((await run(() => bad("HTTP 403 on tokenizer.json"), {})).code, "TOKENIZER_DOWNLOAD");
  assert.equal((await run(() => bad("Failed to fetch model.onnx"), {})).code, "MODEL_DOWNLOAD");
  assert.equal((await run(() => bad("Failed to create ONNX inference session"), {})).code, "ONNX_INITIALIZATION");
  assert.equal((await run(async () => async () => ({data:[0]}), {})).code, "WARMUP_INVALID_VECTOR");
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run([node, "-e", harness], input=worker, text=True,
                            capture_output=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_android_embedding_page_and_worker_are_packaged_without_render():
    root = FRONTEND.parent
    gradle = (root / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    runtime = (root / "android/app/src/main/java/fr/dikevia/commercial/core/api/NativeQueryEmbeddingRuntime.kt").read_text(encoding="utf-8")
    assert 'rootProject.file("../frontend/native-embedding.html")' in gradle
    assert 'rootProject.file("../frontend/legal-embedding-worker.js")' in gradle
    assert 'variant.sources.assets?.addGeneratedSourceDirectory(' in gradle
    assert 'SyncEmbeddingAssets::outputDirectory' in gradle
    assert 'androidx.webkit:webkit:' in gradle
    assert 'https://${WebViewAssetLoader.DEFAULT_DOMAIN}' in runtime
    assert 'assetLoader.shouldInterceptRequest(url)' in runtime
    assert 'url.path in localPaths' in runtime
    assert 'requested.path != "/static/native-embedding.html"' in runtime
    assert 'settings.allowFileAccess = false' in runtime
    assert 'settings.allowUniversalAccessFromFileURLs = false' in runtime


def test_a_failed_native_embedding_runtime_can_be_restarted_before_the_next_benchmark():
    root = FRONTEND.parent
    sources = root / "android/app/src/main/java/fr/dikevia/commercial"
    runtime = (sources / "core/api/NativeQueryEmbeddingRuntime.kt").read_text(encoding="utf-8")
    activity = (sources / "NativePreviewActivity.kt").read_text(encoding="utf-8")
    benchmark = activity.split("private fun startBenchmark(", 1)[1].split("private fun stopBenchmark(", 1)[0]
    assert "runtimeDisabled || disposed || (warmupTimedOut && !pageReady)" in runtime
    assert "warmupTimedOut = true" in runtime
    assert "currentRuntime == null || currentRuntime.needsRestart" in benchmark
    assert benchmark.index("currentRuntime?.dispose()") < benchmark.index("benchmarkRuntime.benchmarkPreflight()")
    assert benchmark.index("if (probe.vector == null)") < benchmark.index("benchmarkStore.createCampaign")
    assert "Toast.makeText(this, message, Toast.LENGTH_LONG).show()" in benchmark
