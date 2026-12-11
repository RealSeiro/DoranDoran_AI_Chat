package kr.dorandoran

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

private const val CHANNEL = "daily-conversation"
internal const val OPEN_TALK = "kr.dorandoran.OPEN_TALK"

private object DailyNotifications {

    @Synchronized
    fun show(context: Context, messageId: String? = null): Boolean {
        val manager = context.getSystemService(NotificationManager::class.java)
        if (!manager.areNotificationsEnabled() ||
            (Build.VERSION.SDK_INT >= 33 &&
                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
        ) return false
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "일일 대화 알림", NotificationManager.IMPORTANCE_DEFAULT))
        if (manager.getNotificationChannel(CHANNEL).importance == NotificationManager.IMPORTANCE_NONE) return false
        val preferences = context.getSharedPreferences("daily-notifications", Context.MODE_PRIVATE)
        val recent = preferences.getString("recent-message-ids", null)?.lineSequence()?.toList().orEmpty()
        if (messageId != null && messageId in recent) return true

        val destination = Intent(context, MainActivity::class.java)
            .setAction(OPEN_TALK)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val click = PendingIntent.getActivity(context, 0, destination, PendingIntent.FLAG_IMMUTABLE)
        val notification = Notification.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("도란도란")
            .setContentText("오늘도 이야기 나눠 볼까요?")
            .setContentIntent(click)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setAutoCancel(true)
            .build()
        try {
            manager.notify(CHANNEL, 1, notification)
        } catch (_: SecurityException) {
            return false
        }
        if (messageId != null) {
            preferences.edit().putString("recent-message-ids", (recent + messageId).takeLast(64).joinToString("\n")).apply()
        }
        return true
    }
}

class DailyMessageService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) {
        // Provisional data-only payload. Confirm the field with the sending service before integration.
        if (message.data["type"] != "daily_conversation") return
        val id = message.messageId ?: return
        DailyNotifications.show(this, id)
    }
}
