package com.pocketdesk.pocketdesk

import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.OpenableColumns
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import java.util.UUID

class MainActivity : FlutterActivity() {
    companion object {
        private const val SHARE_CHANNEL = "com.pocketdesk.pocketdesk/share"
        private const val CLIPBOARD_CHANNEL = "com.pocketdesk.pocketdesk/clipboard"
        private const val DEVICE_CHANNEL = "com.pocketdesk.pocketdesk/device"
        private const val AUDIO_CHANNEL = "com.pocketdesk.pocketdesk/audio"
        private const val ALLOWED_RELEASE_PREFIX =
            "https://github.com/Abhishek-karma/PocketDesk/releases"
        private const val EXTRA_IS_SENSITIVE_LEGACY = "android.content.extra.IS_SENSITIVE"
        private const val MAX_SHARED_FILE_BYTES = 2L * 1024L * 1024L * 1024L
        private const val COPY_BUFFER_BYTES = 64 * 1024
        private const val SHARED_CACHE_DIR = "shared"
    }

    private var shareChannel: MethodChannel? = null
    private var clipboardChannel: MethodChannel? = null
    private var deviceChannel: MethodChannel? = null
    private var audioChannel: MethodChannel? = null
    private var audioPlayer: AudioStreamPlayer? = null
    private var notificationChannel: MethodChannel? = null
    private var notifications: PocketDeskNotifications? = null
    private var pendingPermissionResult: MethodChannel.Result? = null
    private var shareHandlerReady = false
    private val pendingFiles = mutableListOf<Map<String, Any>>()

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        val channel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            SHARE_CHANNEL,
        )
        shareChannel = channel
        channel.setMethodCallHandler { call, result ->
            when (call.method) {
                "consumePendingFiles" -> {
                    shareHandlerReady = true
                    val snapshot = pendingFiles.toList()
                    pendingFiles.clear()
                    result.success(snapshot)
                }
                "cleanupSharedFile" -> {
                    val path = call.argument<String>("path")
                    result.success(cleanupFile(path))
                }
                else -> result.notImplemented()
            }
        }
        val clipChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            CLIPBOARD_CHANNEL,
        )
        clipboardChannel = clipChannel
        clipChannel.setMethodCallHandler { call, result ->
            when (call.method) {
                "readText" -> result.success(readClipboardSafely())
                else -> result.notImplemented()
            }
        }
        val devChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            DEVICE_CHANNEL,
        )
        deviceChannel = devChannel
        devChannel.setMethodCallHandler { call, result ->
            when (call.method) {
                "getDeviceName" -> result.success(resolveDeviceName())
                "openReleaseUrl" -> {
                    val url = call.argument<String>("url")
                    result.success(openReleaseUrl(url))
                }
                else -> result.notImplemented()
            }
        }
        val audioHelper = AudioStreamPlayer()
        audioPlayer = audioHelper
        val aChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            AUDIO_CHANNEL,
        )
        audioChannel = aChannel
        aChannel.setMethodCallHandler { call, result ->
            when (call.method) {
                "start" -> {
                    val sampleRate = call.argument<Int>("sampleRate") ?: 48000
                    val channels = call.argument<Int>("channels") ?: 2
                    result.success(runCatching {
                        audioHelper.start(sampleRate, channels)
                        true
                    }.getOrDefault(false))
                }
                "feed" -> {
                    val packet = call.argument<ByteArray>("packet")
                    if (packet != null) audioHelper.feed(packet)
                    result.success(true)
                }
                "setMuted" -> {
                    audioHelper.setMuted(call.argument<Boolean>("muted") ?: false)
                    result.success(true)
                }
                "stop" -> {
                    audioHelper.stop()
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }
        val notifHelper = PocketDeskNotifications(this)
        notifications = notifHelper
        val notifChannel = MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            PocketDeskNotifications.CHANNEL_NAME,
        )
        notificationChannel = notifChannel
        notifChannel.setMethodCallHandler { call, result ->
            when (call.method) {
                "requestPermission" -> {
                    val immediate = notifHelper.requestPermissionIfNeeded()
                    if (immediate != null) {
                        result.success(immediate)
                    } else {
                        pendingPermissionResult?.success(false)
                        pendingPermissionResult = result
                    }
                }
                "showConnection" -> {
                    val title = call.argument<String>("title").orEmpty()
                    val body = call.argument<String>("body").orEmpty()
                    val ongoing = call.argument<Boolean>("ongoing") ?: false
                    result.success(notifHelper.showConnection(title, body, ongoing))
                }
                "clearConnection" -> {
                    notifHelper.clearConnection()
                    result.success(true)
                }
                "showUpdate" -> {
                    val title = call.argument<String>("title").orEmpty()
                    val body = call.argument<String>("body").orEmpty()
                    val url = call.argument<String>("url")
                    result.success(notifHelper.showUpdate(title, body, url))
                }
                "clearAll" -> {
                    notifHelper.clearAll()
                    result.success(true)
                }
                else -> result.notImplemented()
            }
        }
        Thread { sweepStaleSharedFiles() }.start()
        handleShareIntent(intent, notify = false)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {        if (requestCode == PocketDeskNotifications.REQUEST_CODE_NOTIFICATIONS) {
            val granted = grantResults.isNotEmpty() &&
                grantResults[0] == android.content.pm.PackageManager.PERMISSION_GRANTED
            pendingPermissionResult?.success(granted)
            pendingPermissionResult = null
            return
        }
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
    }

    override fun onDestroy() {
        audioPlayer?.stop()
        audioPlayer = null
        audioChannel?.setMethodCallHandler(null)
        audioChannel = null
        super.onDestroy()
    }

    private fun resolveDeviceName(): String {
        val raw = try {
            Settings.Global.getString(contentResolver, "device_name")
        } catch (_: Exception) {
            null
        }
        val cleanedSetting = cleanDeviceLabel(raw)
        if (cleanedSetting.isNotEmpty()) return cleanedSetting

        val manufacturer = Build.MANUFACTURER.orEmpty().trim()
        val model = Build.MODEL.orEmpty().trim()
        val combined = if (model.isEmpty()) {
            manufacturer
        } else if (manufacturer.isEmpty() ||
            model.lowercase(Locale.ROOT).startsWith(manufacturer.lowercase(Locale.ROOT))
        ) {
            model
        } else {
            val titled = manufacturer.replaceFirstChar { ch ->
                if (ch.isLowerCase()) ch.titlecase(Locale.ROOT) else ch.toString()
            }
            "$titled $model"
        }
        val cleaned = cleanDeviceLabel(combined)
        return cleaned.ifEmpty { "Android phone" }
    }

    private fun cleanDeviceLabel(value: String?): String {
        if (value.isNullOrBlank()) return ""
        return value
            .filter { ch -> ch.code >= 0x20 && ch.code != 0x7F }
            .trim()
            .take(64)
    }

    private fun openReleaseUrl(url: String?): Boolean {
        if (url.isNullOrBlank() || !url.startsWith(ALLOWED_RELEASE_PREFIX)) {
            return false
        }
        return try {
            val uri = Uri.parse(url)
            if (uri.scheme != "https" || uri.host != "github.com") return false
            val viewIntent = Intent(Intent.ACTION_VIEW, uri).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(viewIntent)
            true
        } catch (_: Exception) {
            false
        }
    }

    private fun sweepStaleSharedFiles() {
        try {
            val dir = File(cacheDir, SHARED_CACHE_DIR)
            if (!dir.isDirectory) return
            val cutoff = System.currentTimeMillis() - 24L * 60L * 60L * 1000L
            dir.listFiles()?.forEach { file ->
                if (file.isFile && file.lastModified() < cutoff) {
                    file.delete()
                }
            }
        } catch (_: Exception) {
        }
    }

    private fun readClipboardSafely(): Map<String, Any?> {
        return try {
            val manager = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                ?: return mapOf("sensitive" to false, "text" to null)
            val description = manager.primaryClipDescription
                ?: return mapOf("sensitive" to false, "text" to null)
            val extras = description.extras
            val sensitive = extras != null && (
                (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                    extras.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false)) ||
                    extras.getBoolean(EXTRA_IS_SENSITIVE_LEGACY, false)
                )
            // Skip without reading primaryClip when marked sensitive.
            if (sensitive) {
                return mapOf("sensitive" to true, "text" to null)
            }
            val clip = manager.primaryClip
            if (clip == null || clip.itemCount == 0) {
                return mapOf("sensitive" to false, "text" to null)
            }
            val isText = description.hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN) ||
                description.hasMimeType(ClipDescription.MIMETYPE_TEXT_HTML)
            if (!isText) {
                return mapOf("sensitive" to false, "text" to null)
            }
            val item = clip.getItemAt(0)
            // Never open content/file URI streams via coerceToText.
            if (item.uri != null) {
                return mapOf("sensitive" to false, "text" to null)
            }
            val text = item.text?.toString()
            mapOf("sensitive" to false, "text" to text)
        } catch (_: Exception) {
            mapOf("sensitive" to false, "text" to null)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleShareIntent(intent, notify = true)
    }

    private fun handleShareIntent(intent: Intent?, notify: Boolean) {
        if (intent == null) return
        val action = intent.action ?: return
        val uris = when (action) {
            Intent.ACTION_SEND -> listOfNotNull(readSingleUri(intent))
            Intent.ACTION_SEND_MULTIPLE -> readMultipleUris(intent)
            else -> return
        }
        // Clear consumed action so configuration changes never re-copy shares.
        intent.action = null
        if (uris.isEmpty()) return

        Thread {
            val copied = mutableListOf<Map<String, Any>>()
            var aggregate = 0L
            for (uri in uris) {
                // Reject non-content URIs so untrusted callers cannot read local files.
                if (uri.scheme != "content") continue
                val item = copyContentUri(uri) ?: continue
                val size = (item["size"] as? Long) ?: 0L
                if (aggregate + size > MAX_SHARED_FILE_BYTES) {
                    (item["path"] as? String)?.let { cleanupFile(it) }
                    break
                }
                aggregate += size
                copied.add(item)
            }
            if (copied.isEmpty()) return@Thread
            runOnUiThread {
                if ((notify || shareHandlerReady) && shareChannel != null) {
                    shareChannel?.invokeMethod("onSharedFiles", copied)
                } else {
                    pendingFiles.addAll(copied)
                }
            }
        }.start()
    }

    private fun readSingleUri(intent: Intent): Uri? {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableExtra(Intent.EXTRA_STREAM)
        }
    }

    private fun readMultipleUris(intent: Intent): List<Uri> {
        val list = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
        } else {
            @Suppress("DEPRECATION")
            intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)
        }
        return list ?: emptyList()
    }

    private fun copyContentUri(uri: Uri): Map<String, Any>? {
        val (displayName, declaredSize) = queryMetadata(uri)
        if (declaredSize != null && declaredSize > MAX_SHARED_FILE_BYTES) {
            return null
        }
        val safeName = sanitizeDisplayName(displayName)
        val dir = File(cacheDir, SHARED_CACHE_DIR).apply { mkdirs() }
        val target = File(dir, "${UUID.randomUUID()}_$safeName")
        var total = 0L
        return try {
            val input = contentResolver.openInputStream(uri) ?: return null
            input.use { stream ->
                FileOutputStream(target).use { output ->
                    val buffer = ByteArray(COPY_BUFFER_BYTES)
                    while (true) {
                        val read = stream.read(buffer)
                        if (read <= 0) break
                        total += read
                        if (total > MAX_SHARED_FILE_BYTES) {
                            target.delete()
                            return null
                        }
                        output.write(buffer, 0, read)
                    }
                }
            }
            mapOf(
                "path" to target.absolutePath,
                "name" to safeName,
                "size" to total,
            )
        } catch (_: Exception) {
            target.delete()
            null
        }
    }

    private fun queryMetadata(uri: Uri): Pair<String, Long?> {
        var name: String? = null
        var size: Long? = null
        try {
            contentResolver.query(
                uri,
                arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE),
                null,
                null,
                null,
            )?.use { cursor ->
                if (cursor.moveToFirst()) {
                    val nameIdx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                    if (nameIdx >= 0 && !cursor.isNull(nameIdx)) {
                        name = cursor.getString(nameIdx)
                    }
                    val sizeIdx = cursor.getColumnIndex(OpenableColumns.SIZE)
                    if (sizeIdx >= 0 && !cursor.isNull(sizeIdx)) {
                        val value = cursor.getLong(sizeIdx)
                        if (value >= 0L) size = value
                    }
                }
            }
        } catch (_: Exception) {
            // Fall back to URI segment below.
        }
        val fallback = uri.lastPathSegment ?: "shared_file"
        return Pair(name?.takeIf { it.isNotBlank() } ?: fallback, size)
    }

    private fun sanitizeDisplayName(raw: String): String {
        val base = raw.replace('\\', '/').substringAfterLast('/')
        val cleaned = base
            .filter { ch -> ch.code >= 0x20 && ch.code != 0x7F }
            .replace(Regex("""[<>:"|?*]"""), "_")
            .trim()
            .trim('.')
        return if (cleaned.isEmpty()) "shared_file" else cleaned.take(180)
    }

    private fun cleanupFile(path: String?): Boolean {
        if (path.isNullOrBlank()) return false
        return try {
            val root = File(cacheDir, SHARED_CACHE_DIR).canonicalFile
            val target = File(path).canonicalFile
            if (target.parentFile != root) return false
            target.delete()
        } catch (_: Exception) {
            false
        }
    }
}
