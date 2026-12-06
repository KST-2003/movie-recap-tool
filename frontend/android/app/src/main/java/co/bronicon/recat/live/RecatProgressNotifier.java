package co.bronicon.recat.live;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.os.Build;
import android.os.SystemClock;
import android.view.View;
import android.widget.RemoteViews;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.graphics.drawable.IconCompat;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

import co.bronicon.recat.R;

/**
 * The Android twin of the iPhone Live Activity (owner, 2026-12-07): ONE ongoing notification showing the video being made.
 * Android 16+: the system "Live Update" progress style (segmented bar in the Recat colours, the cat as the tracker, a "58%" chip in the
 * status bar). Android 15 and older: our own dark Recat card (layouts recat_progress_small / _big).
 * Moved by the app while it is open (RecatLiveActivityPlugin) and by the server's Firebase data messages while it is closed
 * (RecatMessagingService). State keys = backend/live_activity.py and the iPhone ContentState: phase, progress, step, etaEnd, queuePos, part, parts.
 * Labels are drawn here in the app's language (Burmese AI-written, needs a native read).
 */
public final class RecatProgressNotifier {
    static final String CHANNEL = "recat_progress";       // quiet: progress updates never buzz
    static final String CHANNEL_DONE = "recat_progress_done";   // the "ready" / "failed" moment may make a sound
    static final int ID = 4711;
    static final String PREFS = "recat_live";

    private static final int VIOLET = 0xFF8B5CF6, LAVENDER = 0xFFC4A6FF, BLUSH = 0xFFFFB6D9, POPCORN = 0xFFFFD976;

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

    /** Draws (or updates) the notification. `at` = when this state was made (ms); an older state than the one shown is ignored. */
    public static synchronized void show(Context c, JSONObject s, String title, String lang, String kind, long at) {
        SharedPreferences p = prefs(c);
        if (at > 0 && at < p.getLong("shown_at", 0)) return;   // Firebase messages can arrive out of order
        p.edit().putLong("shown_at", at > 0 ? at : System.currentTimeMillis())
                .putString("title", title).putString("lang", lang).putString("kind", kind).apply();
        String phase = s.optString("phase", "working");
        if ("cancelled".equals(phase)) { cancel(c); return; }
        if (!NotificationManagerCompat.from(c).areNotificationsEnabled()) return;
        ensureChannels(c);

        Labels l = new Labels(lang);
        boolean finished = "done".equals(phase) || "failed".equals(phase);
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
                .setSubText(title)
                .setContentIntent(openApp(c))
                .setOnlyAlertOnce(!finished)
                .setOngoing(!finished && !"device".equals(phase))
                .setAutoCancel(finished || "device".equals(phase))
                .setCategory(NotificationCompat.CATEGORY_PROGRESS)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setSilent(!finished)
                .setLargeIcon(cat(c));
        if (showEta) {
            b.setWhen(etaEnd).setShowWhen(true).setUsesChronometer(true).setChronometerCountDown(true);
        } else {
            b.setShowWhen(false);
        }
        if ("done".equals(phase)) b.setTimeoutAfter(4L * 3600 * 1000);

        if (Build.VERSION.SDK_INT >= 36 && !forceCard) {
            // Android 16 Live Update: system progress style, promoted (status-bar chip, top of the shade, lock screen)
            NotificationCompat.ProgressStyle ps = new NotificationCompat.ProgressStyle()
                    .setStyledByProgress(false)
                    .setProgress((int) Math.round(progress * 1000))
                    .setProgressTrackerIcon(IconCompat.createWithBitmap(catSmall(c)));
            int parts = s.optInt("parts", 0);
            List<NotificationCompat.ProgressStyle.Segment> segs = new ArrayList<>();
            List<NotificationCompat.ProgressStyle.Point> points = new ArrayList<>();
            if ("done".equals(phase)) {
                segs.add(new NotificationCompat.ProgressStyle.Segment(1000).setColor(POPCORN));
            } else if (parts > 1) {   // Long video: one segment per part
                int[] cols = {VIOLET, LAVENDER, BLUSH};
                for (int i = 0; i < parts; i++) segs.add(new NotificationCompat.ProgressStyle.Segment(Math.max(1, 1000 / parts)).setColor(cols[i % cols.length]));
            } else {                  // upload | translate | voice | render
                int[] cols = {LAVENDER, VIOLET, BLUSH, POPCORN};
                for (int i = 0; i < 4; i++) segs.add(new NotificationCompat.ProgressStyle.Segment(250).setColor(cols[i]));
                for (int i = 1; i < 4; i++) points.add(new NotificationCompat.ProgressStyle.Point(i * 250).setColor(Color.WHITE));
            }
            ps.setProgressSegments(segs);
            if (!points.isEmpty()) ps.setProgressPoints(points);
            b.setStyle(ps);
            if (!finished) {
                b.setRequestPromotedOngoing(true);
                b.setShortCriticalText("queued".equals(phase) && s.has("queuePos") ? "#" + s.optInt("queuePos") : pct + "%");
            }
        } else {
            // our own Recat card
            RemoteViews small = new RemoteViews(c.getPackageName(), R.layout.recat_progress_small);
            RemoteViews big = new RemoteViews(c.getPackageName(), R.layout.recat_progress_big);
            String pctText = "done".equals(phase) ? "🍿" : "failed".equals(phase) ? "!" : "queued".equals(phase) && s.has("queuePos") ? "#" + s.optInt("queuePos") : pct + "%";
            for (RemoteViews v : new RemoteViews[]{small, big}) {
                v.setTextViewText(R.id.headline, headline);
                v.setTextViewText(R.id.percent, pctText);
                v.setProgressBar(R.id.bar, 1000, (int) Math.round(Math.max(0.03, progress) * 1000), false);
            }
            big.setTextViewText(R.id.brand, "RECAT STUDIO" + (title == null || title.isEmpty() ? "" : "  ·  " + title));
            big.setTextViewText(R.id.step, step);
            big.setTextViewText(R.id.stages, l.stages(s));
            big.setViewVisibility(R.id.bar, "done".equals(phase) ? View.GONE : View.VISIBLE);
            big.setViewVisibility(R.id.bar_done, "done".equals(phase) ? View.VISIBLE : View.GONE);
            if (showEta) {
                big.setViewVisibility(R.id.eta, View.VISIBLE);
                big.setChronometer(R.id.eta, SystemClock.elapsedRealtime() + (etaEnd - System.currentTimeMillis()), "⏱ %s " + l.left(), true);
                big.setChronometerCountDown(R.id.eta, true);
            } else {
                big.setViewVisibility(R.id.eta, View.GONE);
            }
            b.setStyle(new NotificationCompat.DecoratedCustomViewStyle())
                    .setCustomContentView(small)
                    .setCustomBigContentView(big)
                    .setCustomHeadsUpContentView(small);
        }
        try {
            NotificationManagerCompat.from(c).notify(ID, b.build());
        } catch (SecurityException ignored) {   // notifications not allowed
        }
    }

    static boolean forceCard = false;   // debug: draw the Android 15 card on Android 16 too

    /** Debug builds: adb shell am start -n co.bronicon.recat/.MainActivity --es recat_demo working [--es recat_lang my] [--ez recat_card true] */
    public static void demo(Context c, Intent intent) {
        String phase = intent == null ? null : intent.getStringExtra("recat_demo");
        if (phase == null) return;
        forceCard = intent.getBooleanExtra("recat_card", false);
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
            prefs(c).edit().putLong("shown_at", 0).apply();
            show(c, s, "The Billionaire's Secret Sister", lang, kind, System.currentTimeMillis());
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

    private static Bitmap catBitmap;

    private static Bitmap cat(Context c) {
        if (catBitmap == null) catBitmap = BitmapFactory.decodeResource(c.getResources(), R.drawable.recat_cat);
        return catBitmap;
    }

    private static Bitmap catSmall(Context c) {
        return Bitmap.createScaledBitmap(cat(c), 72, 72, true);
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

        /** "● Upload  ● Translate  ○ Voice  ○ Render" (or "Part 2/5" for a Long video) */
        String stages(JSONObject s) {
            int parts = s.optInt("parts", 0);
            boolean done = "done".equals(s.optString("phase"));
            if (parts > 1) {
                int part = done ? parts : s.optInt("part", 1);
                StringBuilder sb = new StringBuilder();
                for (int i = 1; i <= Math.min(parts, 12); i++) sb.append(i < part || done ? "●" : i == part ? "◉" : "○");
                return sb.append("  ").append(part).append("/").append(parts).toString();
            }
            String[] names = {t("Upload", "တင်"), t("Translate", "ဘာသာပြန်"), t("Voice", "အသံ"), t("Render", "ပြုလုပ်")};
            int now;
            switch (s.optString("step", "")) {
                case "upload": now = 0; break;
                case "voice": case "fit": now = 2; break;
                case "render": case "sound": case "device": case "join": now = 3; break;
                case "done": now = 4; break;
                default: now = 1;
            }
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < 4; i++) sb.append(i < now ? "● " : i == now ? "◉ " : "○ ").append(names[i]).append(i < 3 ? "   " : "");
            return sb.toString();
        }

        String left() { return t("left", "ကျန်"); }
    }
}
