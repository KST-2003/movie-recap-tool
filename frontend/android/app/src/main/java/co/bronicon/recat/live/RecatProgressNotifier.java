package co.bronicon.recat.live;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.os.Build;
import android.os.SystemClock;
import android.view.View;
import android.widget.RemoteViews;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;

import org.json.JSONObject;


import co.bronicon.recat.R;

/**
 * The Android twin of the iPhone Live Activity (owner, 2026-12-07): ONE ongoing notification showing the video being made.
 * Every Android version: our own dark Recat card (layouts recat_progress_small / _big), drawn like the iPhone Live Activity: glow, the cat
 * with a done / failed badge, two-colour RECAT STUDIO, a progress bar and an icon per stage (upload, translate, voice, render).
 * (Android 16's system "Live Update" style was dropped on 2026-12-08: it showed grey squares and the file id; the status-bar chip went with it.)
 * Moved by the app while it is open (RecatLiveActivityPlugin) and by the server's Firebase data messages while it is closed
 * (RecatMessagingService). State keys = backend/live_activity.py and the iPhone ContentState: phase, progress, step, etaEnd, queuePos, part, parts.
 * Labels are drawn here in the app's language (Burmese AI-written, needs a native read).
 */
public final class RecatProgressNotifier {
    static final String CHANNEL = "recat_progress";       // quiet: progress updates never buzz
    static final String CHANNEL_DONE = "recat_progress_done";   // the "ready" / "failed" moment may make a sound
    static final int ID = 4711;
    static final String PREFS = "recat_live";

    private static final int VIOLET = 0xFF8B5CF6, LAVENDER = 0xFFC4A6FF, BLUSH = 0xFFFFB6D9, POPCORN = 0xFFFFD976, NIGHT = 0xFF1C0B38;

    private RecatProgressNotifier() {}

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE); }

    static void ensureChannels(Context c) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        if (nm == null) return;
        boolean my = "my".equals(prefs(c).getString("lang", "en"));
        NotificationChannel quiet = new NotificationChannel(CHANNEL, my ? "ဗီဒီယို တိုးတက်မှု" : "Video progress", NotificationManager.IMPORTANCE_DEFAULT);
        quiet.setSound(null, null);
        quiet.enableVibration(false);
        quiet.setShowBadge(false);
        quiet.setDescription("The video being made, step by step");
        NotificationChannel done = new NotificationChannel(CHANNEL_DONE, my ? "ဗီဒီယို အသင့်ဖြစ်ပြီ" : "Video ready", NotificationManager.IMPORTANCE_HIGH);
        done.setDescription("When your video is ready or could not be made");
        nm.createNotificationChannel(quiet);
        nm.createNotificationChannel(done);
    }

    /** Draws (or updates) the notification. `serverAt` = when the SERVER sent this state (ms, Firebase messages), 0 = from the app.
     * Server messages can arrive late or out of order, and the phone's clock is not the server's, so (owner, 2026-12-08: a card stayed on
     * "Recording the voice-over" after the video was done): a server message older than the last server message is ignored, and once a final
     * state (ready / failed) is shown only another final state may replace it until the app starts a new card. */
    public static synchronized void show(Context c, JSONObject s, String title, String lang, String kind, long serverAt) {
        SharedPreferences p = prefs(c);
        String phase = s.optString("phase", "working");
        boolean finished = "done".equals(phase) || "failed".equals(phase);
        if (serverAt > 0) {
            if (serverAt < p.getLong("push_at", 0)) return;
            if (!finished && p.getBoolean("final", false)) return;
            p.edit().putLong("push_at", serverAt).apply();
        }
        p.edit().putString("title", title).putString("lang", lang).putString("kind", kind).putBoolean("final", finished || "cancelled".equals(phase)).apply();
        if ("cancelled".equals(phase)) { cancel(c); return; }
        if (!"uploading".equals(phase)) clearUploadNotices(c);   // the uploader's own "Uploading your video - Completed" (issue 12)
        if (!NotificationManagerCompat.from(c).areNotificationsEnabled()) return;
        ensureChannels(c);

        Labels l = new Labels(lang);
        double progress = "done".equals(phase) ? 1 : Math.max(0, Math.min(1, s.optDouble("progress", 0)));
        int pct = (int) Math.round(progress * 100);
        String headline = l.headline(s, kind);
        String step = l.step(s);
        long etaEnd = s.has("etaEnd") ? (long) (s.optDouble("etaEnd", 0) * 1000) : 0;
        boolean showEta = !finished && etaEnd > System.currentTimeMillis() + 5000;

        NotificationCompat.Builder b = new NotificationCompat.Builder(c, finished ? CHANNEL_DONE : CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_recat)
                .setColor(VIOLET)
                .setContentTitle(headline)
                .setContentText(step + (title == null || title.isEmpty() ? "" : " · " + title))
                .setContentIntent(openApp(c))
                .setOnlyAlertOnce(!finished)
                .setOngoing(!finished && !"device".equals(phase))
                .setAutoCancel(finished || "device".equals(phase))
                .setCategory(NotificationCompat.CATEGORY_PROGRESS)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setSilent(!finished)
                .setShowWhen(false);
        // never stuck for ever: a card nobody moves any more goes away by itself (app and server both refresh it while a video is made)
        b.setTimeoutAfter("done".equals(phase) ? 4L * 3600 * 1000 : finished ? 3600L * 1000 : "device".equals(phase) ? 2L * 3600 * 1000 : 45L * 60 * 1000);

        // our own Recat card on every Android version (owner, 2026-12-08: the Android 16 system progress style looked nothing like iPhone's)
        RemoteViews small = new RemoteViews(c.getPackageName(), R.layout.recat_progress_small);
        RemoteViews big = new RemoteViews(c.getPackageName(), R.layout.recat_progress_big);
        String pctText = "done".equals(phase) ? "🍿" : "failed".equals(phase) ? "" : "queued".equals(phase) ? (s.has("queuePos") ? "#" + s.optInt("queuePos") : "…") : pct + "%";
        for (RemoteViews v : new RemoteViews[]{small, big}) {
            v.setInt(R.id.card, "setBackgroundResource", "done".equals(phase) ? R.drawable.recat_card_bg_done : R.drawable.recat_card_bg);
            v.setTextViewText(R.id.headline, headline);
            v.setTextViewText(R.id.step, step);
            v.setTextViewText(R.id.percent, pctText);
            v.setTextColor(R.id.percent, "done".equals(phase) ? POPCORN : BLUSH);
            v.setProgressBar(R.id.bar, 1000, (int) Math.round(Math.max(0.03, progress) * 1000), false);
            v.setViewVisibility(R.id.bar, "done".equals(phase) ? View.GONE : View.VISIBLE);
            v.setViewVisibility(R.id.bar_done, "done".equals(phase) ? View.VISIBLE : View.GONE);
            if (finished) {   // done / failed badge on the cat, like iPhone
                v.setViewVisibility(R.id.badge, View.VISIBLE);
                v.setInt(R.id.badge, "setBackgroundResource", "done".equals(phase) ? R.drawable.recat_badge_done : R.drawable.recat_badge_failed);
                v.setImageViewResource(R.id.badge, "done".equals(phase) ? R.drawable.recat_icon_check : R.drawable.recat_icon_alert);
                v.setInt(R.id.badge, "setColorFilter", NIGHT);
            } else {
                v.setViewVisibility(R.id.badge, View.GONE);
            }
        }
        big.setTextViewText(R.id.title, title == null ? "" : title);
        int parts = s.optInt("parts", 0);
        if (parts > 1) {   // Long video: "●●◉○○ 2/5" instead of the four stages
            big.setViewVisibility(R.id.stage_row, View.GONE);
            big.setViewVisibility(R.id.stages, View.VISIBLE);
            big.setTextViewText(R.id.stages, l.stages(s));
        } else {
            big.setViewVisibility(R.id.stage_row, View.VISIBLE);
            big.setViewVisibility(R.id.stages, View.GONE);
            int now = l.milestone(s);
            int[] icons = {R.id.stage0_icon, R.id.stage1_icon, R.id.stage2_icon, R.id.stage3_icon};
            int[] labels = {R.id.stage0_label, R.id.stage1_label, R.id.stage2_label, R.id.stage3_label};
            String[] names = l.stageNames();
            for (int i = 0; i < 4; i++) {
                boolean done = i < now, active = i == now && !finished;
                big.setInt(icons[i], "setBackgroundResource", done ? ("done".equals(phase) ? R.drawable.recat_chip_ready : R.drawable.recat_chip_done)
                        : active ? R.drawable.recat_chip_now : R.drawable.recat_chip_wait);
                big.setInt(icons[i], "setColorFilter", done ? Color.WHITE : active ? VIOLET : 0x80C4A6FF);
                big.setTextViewText(labels[i], names[i]);
                big.setTextColor(labels[i], active ? Color.WHITE : done ? 0xE6C4A6FF : 0x80C4A6FF);
            }
        }
        if (showEta) {
            big.setViewVisibility(R.id.eta_box, View.VISIBLE);
            big.setChronometer(R.id.eta, SystemClock.elapsedRealtime() + (etaEnd - System.currentTimeMillis()), "%s " + l.left(), true);
            big.setChronometerCountDown(R.id.eta, true);
        } else {
            big.setViewVisibility(R.id.eta_box, View.GONE);
        }
        b.setStyle(new NotificationCompat.DecoratedCustomViewStyle())
                .setCustomContentView(small)
                .setCustomBigContentView(big)
                .setCustomHeadsUpContentView(small);
        try {
            NotificationManagerCompat.from(c).notify(ID, b.build());
        } catch (SecurityException ignored) {   // notifications not allowed
        }
    }

    /** Removes the native uploader's finished notices ("Uploading your video - Completed"); its notice of a running upload is kept (Android needs it). */
    static void clearUploadNotices(Context c) {
        try {
            NotificationManager nm = c.getSystemService(NotificationManager.class);
            if (nm == null) return;
            for (android.service.notification.StatusBarNotification n : nm.getActiveNotifications()) {
                if (n.getId() == ID || !c.getPackageName().equals(n.getPackageName())) continue;
                String ch = Build.VERSION.SDK_INT >= 26 ? n.getNotification().getChannelId() : null;
                boolean uploader = ch != null ? ch.contains("uploader") : n.getTag() != null && n.getTag().contains("upload");
                if (uploader && (n.getNotification().flags & android.app.Notification.FLAG_ONGOING_EVENT) == 0) nm.cancel(n.getTag(), n.getId());
            }
        } catch (Exception ignored) {
        }
    }

    /** Debug builds: adb shell am start -n co.bronicon.recat/.MainActivity --es recat_demo working [--es recat_lang my] [--ez recat_card true] */
    public static void demo(Context c, Intent intent) {
        String phase = intent == null ? null : intent.getStringExtra("recat_demo");
        if (phase == null) return;
        String lang = intent.getStringExtra("recat_lang") == null ? "en" : intent.getStringExtra("recat_lang");
        try {
            JSONObject s;
            String kind = "recap";
            switch (phase) {
                case "queued": s = new JSONObject("{\"phase\":\"queued\",\"progress\":0.02,\"step\":\"queue\",\"queuePos\":2}"); break;
                case "done": s = new JSONObject("{\"phase\":\"done\",\"progress\":1,\"step\":\"done\"}"); break;
                case "failed": s = new JSONObject("{\"phase\":\"failed\",\"progress\":0.4,\"step\":\"failed\"}"); break;
                case "long": s = new JSONObject("{\"phase\":\"working\",\"progress\":0.41,\"step\":\"parts\",\"part\":2,\"parts\":5}"); kind = "long"; break;
                default:
                    s = new JSONObject("{\"phase\":\"working\",\"progress\":0.58,\"step\":\"voice\"}");
                    s.put("etaEnd", System.currentTimeMillis() / 1000.0 + 194);
            }
            prefs(c).edit().putLong("push_at", 0).putBoolean("final", false).apply();
            show(c, s, "The Billionaire's Secret Sister", lang, kind, 0);
        } catch (Exception ignored) {
        }
    }

    /** A state that arrived from the server (Firebase data message, RecatMessagingService). */
    public static void fromPush(Context c, java.util.Map<String, String> d) {
        try {
            JSONObject s = new JSONObject(d.get("state"));
            long sent = 0;
            try { sent = Long.parseLong(d.get("sent")) * 1000; } catch (Exception ignored) {}
            SharedPreferences p = prefs(c);
            String title = d.get("title");
            show(c, s, title == null || title.isEmpty() ? p.getString("title", "") : title,
                    d.get("lang") == null ? p.getString("lang", "en") : d.get("lang"), d.get("kind") == null ? "recap" : d.get("kind"), sent);
        } catch (Exception ignored) {
        }
    }

    public static void cancel(Context c) {
        NotificationManagerCompat.from(c).cancel(ID);
    }

    private static PendingIntent openApp(Context c) {
        Intent i = c.getPackageManager().getLaunchIntentForPackage(c.getPackageName());
        if (i == null) i = new Intent();
        i.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(c, 4711, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** English + Burmese texts, the same as the iPhone card (RecatLiveActivityWidget.swift). */
    static final class Labels {
        final boolean my;

        Labels(String lang) { my = "my".equals(lang); }

        String t(String en, String mm) { return my ? mm : en; }

        String headline(JSONObject s, String kind) {
            String phase = s.optString("phase", "working");
            if ("working".equals(phase) && "edit".equals(kind)) return t("Applying your edits", "ပြင်ဆင်ချက်များ ထည့်နေပါသည်");
            if ("working".equals(phase) && "long".equals(kind)) return t("Making your long video", "ဗီဒီယိုရှည် ဖန်တီးနေပါသည်");
            switch (phase) {
                case "uploading": return t("Uploading your video", "ဗီဒီယို တင်နေပါသည်");
                case "queued": return t("Waiting in line", "တန်းစီ စောင့်နေပါသည်");
                case "device": return t("Almost there: open Recat", "နီးပါပြီ - Recat ကိုဖွင့်ပါ");
                case "done": return t("Your video is ready! 🍿", "ဗီဒီယို အသင့်ဖြစ်ပါပြီ! 🍿");
                case "failed": return t("We couldn't finish this one", "ဒီဗီဒီယိုကို မပြီးစီးနိုင်ပါ");
                default: return t("Making your video", "ဗီဒီယို ဖန်တီးနေပါသည်");
            }
        }

        String step(JSONObject s) {
            switch (s.optString("step", "")) {
                case "prepare": return t("Getting the video ready", "ဗီဒီယိုကို ပြင်ဆင်နေသည်");
                case "upload": return t("Sending to the studio", "စတူဒီယိုသို့ ပို့နေသည်");
                case "queue": return s.has("queuePos") ? t("You are #" + s.optInt("queuePos") + " in line", "တန်းစီ နံပါတ် " + s.optInt("queuePos")) : t("Starting soon", "မကြာမီ စပါမည်");
                case "detect": return t("Watching the video", "ဗီဒီယိုကို ကြည့်နေသည်");
                case "translate": return t("Translating to Burmese", "မြန်မာလို ဘာသာပြန်နေသည်");
                case "voice": return t("Recording the voice-over", "အသံသွင်းနေသည်");
                case "fit": return t("Fitting the script", "စာသားကို ညှိနေသည်");
                case "render": return t("Rendering the picture", "ရုပ်ထွက်ကို ပြုလုပ်နေသည်");
                case "sound": return t("Mixing the sound", "အသံကို ရောစပ်နေသည်");
                case "device": return t("Tap to finish on this phone", "ဤဖုန်းတွင် အပြီးသတ်ရန် နှိပ်ပါ");
                case "parts":
                    if (s.has("part") && s.has("parts")) return t("Part " + s.optInt("part") + " of " + s.optInt("parts"), "အပိုင်း " + s.optInt("part") + " / " + s.optInt("parts"));
                    return t("Making the parts", "အပိုင်းများ ပြုလုပ်နေသည်");
                case "join": return t("Joining the parts", "အပိုင်းများ ဆက်နေသည်");
                case "done": return t("Tap to watch it", "ကြည့်ရန် နှိပ်ပါ");
                case "failed": return t("Open Recat to see why", "အကြောင်းရင်းကို Recat တွင် ကြည့်ပါ");
                default: return t("Working on it", "လုပ်ဆောင်နေသည်");
            }
        }

        /** Long video: "●●◉○○  2/5" */
        String stages(JSONObject s) {
            int parts = s.optInt("parts", 0);
            boolean done = "done".equals(s.optString("phase"));
            int part = done ? parts : s.optInt("part", 1);
            StringBuilder sb = new StringBuilder();
            for (int i = 1; i <= Math.min(parts, 12); i++) sb.append(i < part || done ? "●" : i == part ? "◉" : "○");
            return sb.append("  ").append(Math.min(part, parts)).append("/").append(parts).toString();
        }

        String[] stageNames() { return new String[]{t("Upload", "တင်"), t("Translate", "ဘာသာပြန်"), t("Voice", "အသံ"), t("Render", "ပြုလုပ်")}; }

        /** Which of the four stages runs now (4 = all done); same as milestone() in the iPhone card. */
        int milestone(JSONObject s) {
            if ("done".equals(s.optString("phase"))) return 4;
            switch (s.optString("step", "")) {
                case "prepare": case "upload": return 0;
                case "voice": case "fit": case "parts": return 2;
                case "render": case "sound": case "device": case "join": return 3;
                case "done": return 4;
                default: return 1;
            }
        }

        String left() { return t("left", "ကျန်"); }
    }
}
