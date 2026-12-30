package com.pocketdesk.pocketdesk

import android.Manifest
import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build

class PocketDeskNotifications(private val activity: Activity) {
    companion object {
        const val CHANNEL_NAME = "com.pocketdesk.pocketdesk/notifications"
        private const val CONNECTION_CHANNEL_ID = "pocketdesk_connection"
        private const val UPDATES_CHANNEL_ID = "pocketdesk_updates"
        private const val CONNECTION_NOTIFICATION_ID = 1001
        private const val UPDATE_NOTIFICATION_ID = 1002
        const val REQUEST_CODE_NOTIFICATIONS = 4201
        private const val ALLOWED_RELEASE_PREFIX =
            "https://github.com/Abhishek-karma/PocketDesk/releases"
        private const val NOTIFICATION_ACCENT_COLOR = 0xFF2563EB.toInt()
    }

    private val manager: NotificationManager?
        get() = activity.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager

    fun canPost(): Boolean {
        val mgr = manager ?: return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = activity.checkSelfPermission(
                Manifest.permission.POST_NOTIFICATIONS,
            ) == PackageManager.PERMISSION_GRANTED
            if (!granted) return false
        }
        return mgr.areNotificationsEnabled()
    }

    fun requestPermissionIfNeeded(): Boolean? {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            return manager?.areNotificationsEnabled() ?: false
        }
        val granted = activity.checkSelfPermission(
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
        if (granted) return true
        activity.requestPermissions(
            arrayOf(Manifest.permission.POST_NOTIFICATIONS),
            REQUEST_CODE_NOTIFICATIONS,
        )
        return null
    }

    fun showConnection(title: String, body: String, ongoing: Boolean): Boolean {
        if (!canPost()) return false
        ensureChannels()
        val mgr = manager ?: return false
        val safeTitle = clean(title, 64).ifEmpty { "PocketDesk" }
        val safeBody = clean(body, 140)
        val openIntent = Intent(activity, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pending = PendingIntent.getActivity(
            activity,
            CONNECTION_NOTIFICATION_ID,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            android.app.Notification.Builder(activity, CONNECTION_CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            android.app.Notification.Builder(activity)
        }
        val notification = builder
            .setSmallIcon(R.drawable.ic_stat_pocketdesk)
            .setColor(NOTIFICATION_ACCENT_COLOR)
            .setContentTitle(safeTitle)
            .setContentText(safeBody)
            .setContentIntent(pending)
            .setOnlyAlertOnce(true)
            .setOngoing(ongoing)
            .setAutoCancel(!ongoing)
            .build()
        mgr.notify(CONNECTION_NOTIFICATION_ID, notification)
        return true
    }

    fun clearConnection() {
        manager?.cancel(CONNECTION_NOTIFICATION_ID)
    }

    fun showUpdate(title: String, body: String, url: String?): Boolean {
        if (!canPost()) return false
        ensureChannels()
        val mgr = manager ?: return false
        val safeTitle = clean(title, 64).ifEmpty { "PocketDesk update" }
        val safeBody = clean(body, 160)
        val targetIntent = if (
            !url.isNullOrBlank() &&
            url.startsWith(ALLOWED_RELEASE_PREFIX) &&
            Uri.parse(url).scheme == "https" &&
            Uri.parse(url).host == "github.com"
        ) {
            Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
        } else {
            Intent(activity, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
        }
        val pending = PendingIntent.getActivity(
            activity,
            UPDATE_NOTIFICATION_ID,
            targetIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            android.app.Notification.Builder(activity, UPDATES_CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            android.app.Notification.Builder(activity)
        }
        val notification = builder
            .setSmallIcon(R.drawable.ic_stat_pocketdesk)
            .setColor(NOTIFICATION_ACCENT_COLOR)
            .setContentTitle(safeTitle)
            .setContentText(safeBody)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        mgr.notify(UPDATE_NOTIFICATION_ID, notification)
        return true
    }

    fun clearAll() {
        manager?.cancel(CONNECTION_NOTIFICATION_ID)
        manager?.cancel(UPDATE_NOTIFICATION_ID)
    }

    private fun ensureChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val mgr = manager ?: return
        val connectionChannel = NotificationChannel(
            CONNECTION_CHANNEL_ID,
            "Connection status",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Shows when PocketDesk is connected to or reconnecting to your PC."
            setShowBadge(false)
        }
        val updatesChannel = NotificationChannel(
            UPDATES_CHANNEL_ID,
            "App updates",
            NotificationManager.IMPORTANCE_DEFAULT,
        ).apply {
            description = "Alerts when a newer PocketDesk release is found after you check."
        }
        mgr.createNotificationChannel(connectionChannel)
        mgr.createNotificationChannel(updatesChannel)
    }

    private fun clean(raw: String, maxLen: Int): String {
        return raw
            .filter { ch -> ch.code >= 0x20 && ch.code != 0x7F }
            .trim()
            .take(maxLen)
    }
}
