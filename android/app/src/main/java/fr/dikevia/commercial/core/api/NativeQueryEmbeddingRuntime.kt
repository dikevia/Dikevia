package fr.dikevia.commercial.core.api

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.Color
import android.os.Build
import android.os.SystemClock
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import androidx.webkit.WebViewAssetLoader
import java.io.ByteArrayInputStream
import android.webkit.WebView
import android.webkit.WebViewClient
import android.view.Gravity
import android.widget.FrameLayout
import org.json.JSONObject
import java.net.URI
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicLong

internal data class NativeEmbeddingAttempt(
    val vector: List<Float>?,
    val status: Status,
    val elapsedMs: Long,
    val readinessMs: Long?,
    val pageAttempts: Int,
    val pageHttpStatus: Int?,
    val failureCode: FailureCode?,
    val webViewMajor: Int?,
) {
    enum class FailureCode {
        WASM_UNAVAILABLE, WASM_INITIALIZATION, TOKENIZER_DOWNLOAD, TOKENIZER_INITIALIZATION,
        MODEL_DOWNLOAD, ASSET_DOWNLOAD, ONNX_INITIALIZATION, MODEL_INITIALIZATION_FAILED,
        WARMUP_INFERENCE, WARMUP_INVALID_VECTOR, CSP_BLOCKED, WARMUP_TIMEOUT,
        WORKER_LOAD_FAILED, WORKER_START_FAILED, MODEL_RUNTIME_FAILED,
    }

    enum class Status { ENCODED, NOT_INITIALIZED, PAGE_NETWORK, PAGE_HTTP, MODEL_FAILED, ENCODING_FAILED, ENCODING_TIMEOUT, INTERRUPTED }

    fun diagnostics() = JSONObject()
        .put("status", status.name)
        .put("encoding_ms", elapsedMs)
        .put("readiness_ms", readinessMs ?: JSONObject.NULL)
        .put("page_attempts", pageAttempts)
        .put("page_http_status", pageHttpStatus ?: JSONObject.NULL)
        .put("failure_code", failureCode?.name ?: JSONObject.NULL)
        .put("webview_major", webViewMajor ?: JSONObject.NULL)
}

/**
 * Runs the same Transformers.js model and preprocessing as the web client,
 * inside the Android WebView. Raw text is never sent to the model host; the normal
 * chat question and the resulting 384-float vector are sent to Dikévia's API.
 *
 * Any model/network/runtime failure returns null so the API safely uses lexical
 * retrieval instead of blocking the user's question.
 */
class NativeQueryEmbeddingRuntime(
    private val activity: Activity,
    appUrl: String
) {
    private val origin = URI(appUrl).let { uri ->
        require(uri.scheme == "https" && !uri.host.isNullOrBlank()) {
            "L'URL du moteur sémantique doit utiliser HTTPS."
        }
        "https://${WebViewAssetLoader.DEFAULT_DOMAIN}"
    }
    // Serve only the APK's shared page and worker from a synthetic HTTPS
    // origin. Render cold starts cannot disable the phone's local encoder.
    private val assetLoader = WebViewAssetLoader.Builder()
        .addPathHandler("/static/", WebViewAssetLoader.AssetsPathHandler(activity))
        .build()
    private val localPaths = setOf("/static/native-embedding.html", "/static/legal-embedding-worker.js")
    private val main = android.os.Handler(android.os.Looper.getMainLooper())
    private val sequence = AtomicLong(1L)
    private val pending = ConcurrentHashMap<Long, CompletableFuture<List<Float>?>>()
    private val texts = ConcurrentHashMap<Long, String>()
    private val readiness = CompletableFuture<Boolean>()
    private val pageRetry = EmbeddingPageRetry()
    private val startedAtMs = SystemClock.elapsedRealtime()
    @Volatile private var readinessMs: Long? = null
    @Volatile private var warmupTimedOut = false
    @Volatile private var terminalStatus: NativeEmbeddingAttempt.Status? = null
    @Volatile private var retryScheduled = false
    @Volatile private var pageAttempts = 1
    @Volatile private var pageHttpStatus: Int? = null
    @Volatile private var failureCode: NativeEmbeddingAttempt.FailureCode? = null
    private val webViewMajor = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
        WebView.getCurrentWebViewPackage()?.versionName?.substringBefore('.')?.toIntOrNull()
    } else null
    private var bridgeUrl = "$origin/static/native-embedding.html?attempt=1"
    @Volatile private var pageReady = false
    @Volatile private var runtimeDisabled = false
    @Volatile private var disposed = false

    @SuppressLint("SetJavaScriptEnabled")
    private val webView: WebView = WebView(activity).apply {
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = false
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.allowFileAccessFromFileURLs = false
        settings.allowUniversalAccessFromFileURLs = false
        settings.javaScriptCanOpenWindowsAutomatically = false
        settings.setSupportMultipleWindows(false)
        settings.cacheMode = android.webkit.WebSettings.LOAD_DEFAULT
        setBackgroundColor(Color.TRANSPARENT)
        alpha = 0f
        isFocusable = false
        isFocusableInTouchMode = false
        addJavascriptInterface(Bridge(), "AndroidEmbedding")
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val requested = request?.url ?: return true
                return requested.scheme != "https" || requested.host != WebViewAssetLoader.DEFAULT_DOMAIN ||
                    requested.path != "/static/native-embedding.html"
            }

            override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                val url = request?.url ?: return null
                if (url.host != WebViewAssetLoader.DEFAULT_DOMAIN) return null
                // Never fall through to a network request on the synthetic host.
                if (url.scheme == "https" && url.path in localPaths) {
                    assetLoader.shouldInterceptRequest(url)?.let { return it }
                }
                return WebResourceResponse(
                    "text/plain", "UTF-8", 404, "Not Found", emptyMap(),
                    ByteArrayInputStream(ByteArray(0)),
                )
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: android.webkit.WebResourceError?
            ) {
                super.onReceivedError(view, request, error)
                if (request?.isForMainFrame == true && request.url.toString() == bridgeUrl) {
                    val failure = when (error?.errorCode) {
                        WebViewClient.ERROR_HOST_LOOKUP, WebViewClient.ERROR_CONNECT,
                        WebViewClient.ERROR_TIMEOUT, WebViewClient.ERROR_IO -> EmbeddingPageRetry.Failure.NETWORK
                        else -> EmbeddingPageRetry.Failure.PERMANENT_HTTP
                    }
                    onBridgeFailure(failure, NativeEmbeddingAttempt.Status.PAGE_NETWORK)
                }
            }

            override fun onReceivedHttpError(
                view: WebView?,
                request: WebResourceRequest?,
                errorResponse: android.webkit.WebResourceResponse?
            ) {
                super.onReceivedHttpError(view, request, errorResponse)
                if (request?.isForMainFrame == true && request.url.toString() == bridgeUrl) {
                    pageHttpStatus = errorResponse?.statusCode
                    onBridgeFailure(
                        EmbeddingPageRetry.Failure.forHttp(pageHttpStatus),
                        NativeEmbeddingAttempt.Status.PAGE_HTTP,
                    )
                }
            }
        }
    }

    @Throws(InterruptedException::class)
    internal fun benchmarkPreflight(): NativeEmbeddingAttempt {
        val waitStarted = SystemClock.elapsedRealtime()
        try {
            // Let the page report its 180 s cold-start watchdog before giving up locally.
            readiness.get(190, TimeUnit.SECONDS)
        } catch (_: TimeoutException) {
            warmupTimedOut = true
            return NativeEmbeddingAttempt(
                null, NativeEmbeddingAttempt.Status.NOT_INITIALIZED,
                SystemClock.elapsedRealtime() - waitStarted, readinessMs,
                pageAttempts, pageHttpStatus, NativeEmbeddingAttempt.FailureCode.WARMUP_TIMEOUT, webViewMajor,
            )
        }
        // Confirm that the real question path works across the JavaScript bridge.
        // This is a fixed local probe. It does not go through the chat API.
        return embedWithDiagnostics("Autotest local de recherche documentaire Dikévia.")
    }

    init {
        main.post {
            if (!disposed) {
                activity.addContentView(
                    webView,
                    FrameLayout.LayoutParams(1, 1, Gravity.TOP or Gravity.START)
                )
                webView.loadUrl(bridgeUrl)
            }
        }
    }

    internal val needsRestart: Boolean
        get() = runtimeDisabled || disposed || (warmupTimedOut && !pageReady)

    fun embedBlocking(text: String): List<Float>? = embedWithDiagnostics(text).vector

    internal fun embedWithDiagnostics(text: String): NativeEmbeddingAttempt {
        val start = SystemClock.elapsedRealtime()
        fun result(status: NativeEmbeddingAttempt.Status, vector: List<Float>? = null) =
            NativeEmbeddingAttempt(
                vector, status, SystemClock.elapsedRealtime() - start, readinessMs, pageAttempts, pageHttpStatus,
                failureCode, webViewMajor,
            )

        if (disposed || runtimeDisabled || text.isBlank()) {
            return result(terminalStatus ?: NativeEmbeddingAttempt.Status.NOT_INITIALIZED)
        }
        val id = sequence.getAndIncrement()
        val future = CompletableFuture<List<Float>?>()
        pending[id] = future
        texts[id] = text.take(5000)
        main.post { dispatch(id) }
        return try {
            val vector = future.get(2_500, TimeUnit.MILLISECONDS)
            if (vector != null) result(NativeEmbeddingAttempt.Status.ENCODED, vector)
            else result(terminalStatus ?: NativeEmbeddingAttempt.Status.ENCODING_FAILED)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            result(NativeEmbeddingAttempt.Status.INTERRUPTED)
        } catch (_: TimeoutException) {
            result(if (pageReady) NativeEmbeddingAttempt.Status.ENCODING_TIMEOUT else NativeEmbeddingAttempt.Status.NOT_INITIALIZED)
        } catch (_: Exception) {
            result(NativeEmbeddingAttempt.Status.ENCODING_FAILED)
        } finally {
            pending.remove(id)
            texts.remove(id)
        }
    }

    private fun onBridgeFailure(failure: EmbeddingPageRetry.Failure, status: NativeEmbeddingAttempt.Status) {
        if (disposed || runtimeDisabled || retryScheduled) return
        pageReady = false
        if (pageRetry.reserveRetry(failure)) {
            retryScheduled = true
            pageAttempts = pageRetry.attempts
            bridgeUrl = "$origin/static/native-embedding.html?attempt=$pageAttempts"
            webView.stopLoading()
            main.postDelayed({
                if (!disposed && !runtimeDisabled) {
                    retryScheduled = false
                    webView.loadUrl(bridgeUrl)
                }
            }, pageRetry.delayMs)
        } else {
            terminalStatus = status
            runtimeDisabled = true
            failAll()
        }
    }

    private fun dispatch(id: Long) {
        if (!pageReady || runtimeDisabled || disposed) return
        val text = texts.remove(id) ?: return
        val script = "window.generateDikeviaEmbedding($id, ${JSONObject.quote(text)});"
        webView.evaluateJavascript(script) { result ->
            if (result != null && result.startsWith("\"Error")) {
                pending.remove(id)?.complete(null)
                texts.remove(id)
            }
        }
    }

    inner class Bridge {
        @JavascriptInterface
        fun onReady() {
            main.post {
                if (runtimeDisabled || disposed || retryScheduled) return@post
                readinessMs = SystemClock.elapsedRealtime() - startedAtMs
                pageHttpStatus = null
                terminalStatus = null
                pageReady = true
                readiness.complete(true)
                texts.keys.toList().forEach(::dispatch)
            }
        }

        @JavascriptInterface
        fun onResult(idValue: String, payload: String) {
            val id = idValue.toLongOrNull() ?: return
            val future = pending.remove(id) ?: return
            texts.remove(id)
            try {
                val result = JSONObject(payload)
                if (result.has("error")) {
                    future.complete(null)
                    return
                }
                val array = result.optJSONArray("embedding") ?: run {
                    future.complete(null)
                    return
                }
                if (array.length() != 384) {
                    future.complete(null)
                    return
                }
                val vector = buildList {
                    for (index in 0 until array.length()) {
                        val value = array.optDouble(index, Double.NaN).toFloat()
                        if (!value.isFinite()) {
                            future.complete(null)
                            return
                        }
                        add(value)
                    }
                }
                future.complete(vector.takeIf { it.sumOf { value -> value.toDouble() * value } in 0.99..1.01 })
            } catch (_: Exception) {
                future.complete(null)
            }
        }

        @JavascriptInterface
        fun onRuntimeError(message: String) {
            main.post {
                if (disposed || runtimeDisabled || retryScheduled) return@post
                failureCode = NativeEmbeddingAttempt.FailureCode.entries.firstOrNull { it.name == message }
                    ?: NativeEmbeddingAttempt.FailureCode.MODEL_INITIALIZATION_FAILED
                onBridgeFailure(EmbeddingPageRetry.Failure.MODEL, NativeEmbeddingAttempt.Status.MODEL_FAILED)
            }
        }
    }

    private fun failAll() {
        pageReady = false
        readiness.complete(false)
        pending.values.forEach { it.complete(null) }
        pending.clear()
        texts.clear()
    }

    fun dispose() {
        if (disposed) return
        disposed = true
        failAll()
        main.post {
            webView.stopLoading()
            webView.removeJavascriptInterface("AndroidEmbedding")
            (webView.parent as? android.view.ViewGroup)?.removeView(webView)
            webView.destroy()
        }
    }
}
