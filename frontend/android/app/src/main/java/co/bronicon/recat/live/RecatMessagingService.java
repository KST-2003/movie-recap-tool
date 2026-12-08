package co.bronicon.recat.live;

import androidx.annotation.NonNull;

import com.google.firebase.messaging.RemoteMessage;

import io.capawesome.capacitorjs.plugins.firebase.messaging.MessagingService;

/**
 * Firebase receiver of the app (replaces the push plugin's own, see AndroidManifest.xml): progress messages from the server
 * (backend/live_activity.py, data "type": "recat_progress") move the progress notification, also when the app is closed;
 * everything else goes to the push plugin as before.
 */
public class RecatMessagingService extends MessagingService {
    @Override
    public void onMessageReceived(@NonNull RemoteMessage message) {
        if ("recat_progress".equals(message.getData().get("type"))) {
            RecatProgressNotifier.fromPush(this, message.getData());
            return;
        }
        RecatForegroundNotifier.show(this, message);   // app open: Android shows nothing by itself
        super.onMessageReceived(message);
    }
}
