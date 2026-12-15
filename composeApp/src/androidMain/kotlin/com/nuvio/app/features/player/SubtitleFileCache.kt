package com.nuvio.app.features.player

import android.content.Context
import android.net.Uri
import android.util.Log
import androidx.core.content.FileProvider
import com.nuvio.app.core.diagnostics.SentryNetworkBreadcrumbInterceptor
import com.nuvio.app.core.network.NetworkErrorInterceptor
import com.nuvio.app.features.streams.redactedForLogs
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.net.URI
import java.util.concurrent.TimeUnit

/**
 * Downloads subtitle files from remote URLs to local cache and provides
 * content:// URIs via FileProvider so external players can read them.
 *
 * Files are reused when the same URL is forwarded again (the URL fingerprint is stored in a
 * sidecar file) and the cache is bounded instead of being wiped on every player launch.
 */
object SubtitleFileCache {
    private const val TAG = "SubtitleFileCache"
    private const val SUBTITLE_CACHE_DIR = "subtitles"
    private const val MAX_CACHE_FILES = 128
    private const val MAX_CACHE_BYTES = 64L * 1024L * 1024L
    private const val MAX_SUBTITLE_BYTES = 16L * 1024L * 1024L
    private const val MAX_PARALLEL_DOWNLOADS = 4

    private var appContext: Context? = null
    private val okHttpClient: OkHttpClient by lazy {
        OkHttpClient
            .Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(30, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .addInterceptor(NetworkErrorInterceptor())
            .addInterceptor(SentryNetworkBreadcrumbInterceptor())
            .build()
    }

    fun initialize(context: Context) {
        appContext = context.applicationContext
    }

    private val cacheDir: File?
        get() = appContext?.let { File(it.cacheDir, SUBTITLE_CACHE_DIR).also { dir -> dir.mkdirs() } }

    /**
     * Downloads subtitle files and returns updated [SubtitleInput] list with
     * content:// URIs instead of HTTP URLs.
     *
     * Subtitles that fail to download are silently skipped (not included in result).
     * Returns null if no subtitles could be downloaded.
     */
    suspend fun cacheSubtitles(subtitles: List<SubtitleInput>): List<SubtitleInput>? {
        if (subtitles.isEmpty()) return null
        val context = appContext ?: return null

        val cached =
            coroutineScope {
                val permits = Semaphore(MAX_PARALLEL_DOWNLOADS)
                subtitles
                    .map { input ->
                        async(Dispatchers.IO) {
                            permits.withPermit {
                                try {
                                    val localUri = downloadToCache(context, input)
                                    if (localUri != null) {
                                        input.copy(url = localUri.toString())
                                    } else {
                                        Log.w(TAG, "Failed to download subtitle: ${input.name}")
                                        null
                                    }
                                } catch (e: Exception) {
                                    Log.w(TAG, "Error caching subtitle: ${input.name}", e)
                                    null
                                }
                            }
                        }
                    }.awaitAll()
            }

        withContext(Dispatchers.IO) { pruneCache() }
        return cached.filterNotNull().ifEmpty { null }
    }

    /**
     * Downloads a single subtitle file and returns a content:// URI.
     */
    private suspend fun downloadToCache(
        context: Context,
        input: SubtitleInput,
    ): Uri? =
        withContext(Dispatchers.IO) {
            val dir = cacheDir ?: return@withContext null
            val extension = guessExtension(input.url)
            val filename = sanitizeFilename("${input.lang}_${input.name}.$extension")
            val file = File(dir, filename)
            val sourceFile = File(dir, "$filename.src")

            if (
                !input.url.startsWith("file:") &&
                file.isFile && file.length() > 0L &&
                sourceFile.isFile && sourceFile.readText() == input.url
            ) {
                return@withContext FileProvider.getUriForFile(
                    context,
                    "${context.packageName}.fileprovider",
                    file,
                )
            }

            val partial = File(dir, "$filename.part")
            try {
                if (input.url.startsWith("file:")) {
                    File(URI(input.url)).copyTo(partial, overwrite = true)
                } else {
                    val request =
                        Request
                            .Builder()
                            .url(input.url)
                            // Subtitle files are immutable assets; conditional requests are enough.
                            .header("Accept", "*/*")
                            .build()
                    okHttpClient.newCall(request).execute().use { response ->
                        if (!response.isSuccessful) {
                            Log.w(TAG, "HTTP ${response.code} downloading subtitle: ${input.url.redactedForLogs()}")
                            return@withContext null
                        }
                        val body = response.body ?: return@withContext null
                        if (body.contentLength() > MAX_SUBTITLE_BYTES) {
                            Log.w(TAG, "Subtitle too large: ${input.url.redactedForLogs()}")
                            return@withContext null
                        }
                        partial.outputStream().use { output ->
                            val inputStream = body.byteStream()
                            val buffer = ByteArray(16 * 1024)
                            var written = 0L
                            while (true) {
                                val read = inputStream.read(buffer)
                                if (read < 0) break
                                written += read
                                if (written > MAX_SUBTITLE_BYTES) {
                                    Log.w(TAG, "Subtitle exceeded size cap: ${input.url.redactedForLogs()}")
                                    return@withContext null
                                }
                                output.write(buffer, 0, read)
                            }
                        }
                    }
                }
                if (!partial.isFile || partial.length() <= 0L) return@withContext null
                if (file.exists()) file.delete()
                if (!partial.renameTo(file)) {
                    partial.copyTo(file, overwrite = true)
                    partial.delete()
                }
                runCatching { sourceFile.writeText(input.url) }
                file.setLastModified(System.currentTimeMillis())
                FileProvider.getUriForFile(
                    context,
                    "${context.packageName}.fileprovider",
                    file,
                )
            } catch (e: Exception) {
                Log.w(TAG, "Failed to download subtitle file: ${input.url.redactedForLogs()}", e)
                file.delete()
                null
            } finally {
                partial.delete()
            }
        }

    /**
     * Removes all cached subtitle files.
     */
    fun clearCache() {
        try {
            cacheDir?.listFiles()?.forEach { it.delete() }
        } catch (e: Exception) {
            Log.w(TAG, "Failed to clear subtitle cache", e)
        }
    }

    private fun pruneCache() {
        val dir = cacheDir ?: return
        val files =
            dir
                .listFiles()
                ?.filter { it.isFile && !it.name.endsWith(".src") && !it.name.endsWith(".part") }
                ?.sortedByDescending { it.lastModified() }
                ?: return
        var keptFiles = 0
        var keptBytes = 0L
        files.forEach { file ->
            val size = file.length()
            if (keptFiles >= MAX_CACHE_FILES || keptBytes + size > MAX_CACHE_BYTES) {
                file.delete()
                File(dir, "${file.name}.src").delete()
            } else {
                keptFiles += 1
                keptBytes += size
            }
        }
    }

    private fun guessExtension(url: String): String {
        val path = url.substringBefore('?').substringBefore('#').trimEnd('/')
        return when {
            path.endsWith(".vtt", ignoreCase = true) -> "vtt"
            path.endsWith(".ass", ignoreCase = true) -> "ass"
            path.endsWith(".ssa", ignoreCase = true) -> "ssa"
            path.endsWith(".ttml", ignoreCase = true) -> "ttml"
            path.endsWith(".dfxp", ignoreCase = true) -> "dfxp"
            else -> "srt"
        }
    }

    private fun sanitizeFilename(name: String): String {
        return name
            .replace(Regex("[^a-zA-Z0-9._\\-]"), "_")
            .take(100) // Limit filename length
    }
}
