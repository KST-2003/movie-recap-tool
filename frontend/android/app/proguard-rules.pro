# R8 / ProGuard rules for the release build (minifyEnabled true).
# Capacitor core ships its own rules (plugin classes and @PluginMethod methods are kept); the plugins below
# are loaded by name or call back into JS, so their packages are kept as well. Everything else is shrunk and renamed.

# Readable crash reports (upload mapping.txt to Play Console with each release).
-keepattributes SourceFile,LineNumberTable,*Annotation*,Signature,InnerClasses,EnclosingMethod,Exceptions
-renamesourcefileattribute SourceFile

# The app's own code (MainActivity and anything a plugin finds by name).
-keep class co.bronicon.recat.** { *; }

# Capacitor plugins installed in this app.
-keep class ee.forgr.** { *; }                              # updater (OTA), uploader, social login
-keep class io.capawesome.capacitorjs.plugins.** { *; }     # Firebase messaging (push)
-keep class com.getcapacitor.community.** { *; }            # AdMob, Media

# Methods the web page calls through addJavascriptInterface.
-keepclassmembers class * {
    @android.webkit.JavascriptInterface <methods>;
}

# Libraries that print notes about optional classes.
-dontwarn org.slf4j.**
-dontwarn javax.annotation.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
