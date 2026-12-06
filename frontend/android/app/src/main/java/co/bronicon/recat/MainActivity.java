package co.bronicon.recat;

import android.os.Bundle;

import com.getcapacitor.BridgeActivity;

import co.bronicon.recat.live.RecatLiveActivityPlugin;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(RecatLiveActivityPlugin.class);   // the app's own plugins (not npm packages) must be registered before super
        super.onCreate(savedInstanceState);
        if ((getApplicationInfo().flags & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0) co.bronicon.recat.live.RecatProgressNotifier.demo(this, getIntent());   // design check, debug builds only
    }
}
