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
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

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
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** 폰의 푸시 주소(토큰)가 바뀌면 서버에 다시 등록한다. 안 하면 하루 1번 알림이 조용히 끊긴다. */
    override fun onNewToken(token: String) {
        val store = PreferencesSessionStore(getSharedPreferences("dorandoran-session", Context.MODE_PRIVATE))
        val url = store.serverUrl ?: return
        val session = store.session ?: return
        scope.launch { runCatching { ServerApi(url, session.token).registerDevice(token) } }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        // 서버(app/scheduler.py)가 보내는 하루 1번 대화 알림: data.type = DAILY_INVITE,
        // data.notification_id = "invite-2026-12-04" 꼴. 같은 날 알림이 두 번 와도 하나만 보이게 이 값으로 거른다.
        if (message.data["type"] != "DAILY_INVITE") return
        val id = message.data["notification_id"] ?: message.messageId ?: return
        DailyNotifications.show(this, id)
    }
}
