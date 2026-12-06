package co.bronicon.recat.live;

import androidx.core.app.NotificationManagerCompat;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import org.json.JSONObject;

import java.util.UUID;

/**
 * Same JS name and methods as the iPhone plugin (frontend/src/liveActivity.js): isAvailable, start, update, end, current.
 * On Android the "activity" is the progress notification (RecatProgressNotifier); the server reaches it through the app's Firebase token,
 * so there is no per-card push token ("env": "fcm").
 */
@CapacitorPlugin(name = "RecatLiveActivity")
public class RecatLiveActivityPlugin extends Plugin {

    private boolean enabled() { return NotificationManagerCompat.from(getContext()).areNotificationsEnabled(); }

    private JSONObject state(PluginCall call) {
        JSObject s = call.getObject("state");
        return s == null ? new JSONObject() : s;
    }

    @PluginMethod
    public void isAvailable(PluginCall call) {
        JSObject r = new JSObject();
        r.put("available", true);
        r.put("enabled", enabled());
        r.put("env", "fcm");
        call.resolve(r);
    }

    @PluginMethod
    public void start(PluginCall call) {
        JSObject r = new JSObject();
        if (!enabled()) { r.put("started", false); r.put("reason", "disabled"); call.resolve(r); return; }
        String id = "and-" + UUID.randomUUID().toString().replace("-", "").substring(0, 20);
        String title = call.getString("title", "");
        String lang = call.getString("lang", "en");
        String kind = call.getString("kind", "recap");
        RecatProgressNotifier.prefs(getContext()).edit().putString("active", id).putLong("shown_at", 0).apply();
        RecatProgressNotifier.show(getContext(), state(call), title, lang, kind, System.currentTimeMillis());
        r.put("started", true);
        r.put("activityId", id);
        r.put("env", "fcm");
        call.resolve(r);
    }

    @PluginMethod
    public void update(PluginCall call) {
        android.content.SharedPreferences p = RecatProgressNotifier.prefs(getContext());
        String active = p.getString("active", null);
        String id = call.getString("activityId", active);
        JSObject r = new JSObject();
        if (active == null || !active.equals(id)) { r.put("updated", false); call.resolve(r); return; }
        RecatProgressNotifier.show(getContext(), state(call), p.getString("title", ""), p.getString("lang", "en"), p.getString("kind", "recap"),
                System.currentTimeMillis());
        r.put("updated", true);
        call.resolve(r);
    }

    @PluginMethod
    public void end(PluginCall call) {
        android.content.SharedPreferences p = RecatProgressNotifier.prefs(getContext());
        JSObject s = call.getObject("state");
        if (s == null || "cancelled".equals(s.optString("phase"))) {
            RecatProgressNotifier.cancel(getContext());
        } else {
            RecatProgressNotifier.show(getContext(), s, p.getString("title", ""), p.getString("lang", "en"), p.getString("kind", "recap"),
                    System.currentTimeMillis());
        }
        p.edit().remove("active").apply();
        JSObject r = new JSObject();
        r.put("ended", 1);
        call.resolve(r);
    }

    @PluginMethod
    public void current(PluginCall call) {
        String active = RecatProgressNotifier.prefs(getContext()).getString("active", null);
        JSObject r = new JSObject();
        if (active != null) { r.put("activityId", active); r.put("env", "fcm"); }
        call.resolve(r);
    }
}
