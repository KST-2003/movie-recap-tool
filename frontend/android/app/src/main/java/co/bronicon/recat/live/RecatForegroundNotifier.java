package co.bronicon.recat.live;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;

import com.google.firebase.messaging.RemoteMessage;

import co.bronicon.recat.MainActivity;
import co.bronicon.recat.R;

/**
 * Announcements (backend/push.py) while the app is OPEN: Android then hands the message to the app and shows nothing itself,
 * so we post the same notification here. In the background / closed, Android shows it and this code is not called.
 * iPhone does this through capacitor.config.json (FirebaseMessaging.presentationOptions).
 */
final class RecatForegroundNotifier {
    private static final String CHANNEL = "recat";   // same as src/push.js and backend/push.py

    private RecatForegroundNotifier() {}

    static void show(Context c, RemoteMessage message) {
        RemoteMessage.Notification n = message.getNotification();
        if (n == null || !NotificationManagerCompat.from(c).areNotificationsEnabled()) return;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            // does nothing when the channel exists: the user's own channel settings are kept
            c.getSystemService(NotificationManager.class)
                    .createNotificationChannel(new NotificationChannel(CHANNEL, "Recat Studio", NotificationManager.IMPORTANCE_HIGH));
        }
        String messageId = message.getMessageId();
        int id = messageId != null ? messageId.hashCode() : (int) System.currentTimeMillis();
        Intent open = new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP);
        NotificationCompat.Builder b = new NotificationCompat.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_recat)
                .setColor(c.getColor(R.color.notification_color))
                .setContentTitle(n.getTitle())
                .setContentText(n.getBody())
                .setStyle(new NotificationCompat.BigTextStyle().bigText(n.getBody()))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setDefaults(NotificationCompat.DEFAULT_ALL)
                .setAutoCancel(true)
                .setContentIntent(PendingIntent.getActivity(c, id, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        try {
            NotificationManagerCompat.from(c).notify(id, b.build());
        } catch (SecurityException e) {
            // permission withdrawn between the check and here: nothing to show
        }
    }
}
