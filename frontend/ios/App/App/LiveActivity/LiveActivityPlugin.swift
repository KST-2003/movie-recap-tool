// Live Activity for the video being made (owner, 2026-12-06). JS side: frontend/src/liveActivity.js. Server side: backend/live_activity.py
// pushes updates through APNs while the app is in the background or closed, using the push token this plugin reports ("pushToken" event).
import Foundation
import Capacitor
import SwiftUI
#if canImport(ActivityKit)
import ActivityKit
#endif

@objc(RecatLiveActivityPlugin)
public class RecatLiveActivityPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "RecatLiveActivityPlugin"
    public let jsName = "RecatLiveActivity"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "isAvailable", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "start", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "update", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "end", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "current", returnType: CAPPluginReturnPromise),
    ]

    private var watched = Set<String>()

    /// Sandbox for builds installed from Xcode (their profile says aps-environment development), production for TestFlight / App Store.
    static let apnsEnv: String = {
        guard let url = Bundle.main.url(forResource: "embedded", withExtension: "mobileprovision"),
              let data = try? Data(contentsOf: url) else { return "production" }
        let text = String(decoding: data, as: UTF8.self)
        if let r = text.range(of: "<key>aps-environment</key>") {
            let tail = text[r.upperBound...].prefix(80)
            if tail.contains("development") { return "sandbox" }
        }
        return "production"
    }()

    public override func load() {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *) {
            // a relaunched app keeps reporting the token of an activity that is still on the lock screen
            for a in Activity<RecatActivityAttributes>.activities { watch(a) }
            #if DEBUG
            // design check in the simulator: xcrun simctl launch booted co.bronicon.recat -RecatLADemo <phase> (Debug builds only)
            if let demo = UserDefaults.standard.string(forKey: "RecatLADemo") { Self.demo(demo) }
            #endif
        }
        #endif
    }

    #if DEBUG && canImport(ActivityKit)
    @available(iOS 16.2, *)
    static func demo(_ phase: String) {
        let states: [String: RecatActivityAttributes.ContentState] = [
            "uploading": .init(phase: "uploading", progress: 0.34, step: "upload"),
            "queued": .init(phase: "queued", progress: 0.02, step: "queue", queuePos: 2),
            "working": .init(phase: "working", progress: 0.58, step: "voice", etaEnd: Date().addingTimeInterval(194).timeIntervalSince1970),
            "device": .init(phase: "device", progress: 0.7, step: "device"),
            "long": .init(phase: "working", progress: 0.41, step: "parts", part: 2, parts: 5),
            "done": .init(phase: "done", progress: 1, step: "done"),
            "failed": .init(phase: "failed", progress: 0.4, step: "failed"),
        ]
        if phase == "snapshots" { snapshots(states); return }
        let s = states[phase] ?? states["working"]!
        let lang = UserDefaults.standard.string(forKey: "RecatLADemoLang") ?? "en"
        Task {
            for old in Activity<RecatActivityAttributes>.activities { await old.end(nil, dismissalPolicy: .immediate) }
            _ = try? Activity.request(attributes: RecatActivityAttributes(title: "The Billionaire's Secret Sister", lang: lang, kind: "recap"),
                                      content: ActivityContent(state: s, staleDate: nil), pushType: nil)
        }
    }

    /// Renders the lock screen card for every phase in both languages into Documents/la-<phase>-<lang>.png (design check).
    @available(iOS 16.2, *)
    static func snapshots(_ states: [String: RecatActivityAttributes.ContentState]) {
        DispatchQueue.main.async {
            let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            for lang in ["en", "my"] {
                for (name, st) in states {
                    let view = RecatLockScreenView(attributes: RecatActivityAttributes(title: "The Billionaire's Secret Sister", lang: lang, kind: name == "long" ? "long" : "recap"), state: st)
                        .frame(width: 370).clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                        .padding(14).background(Color(white: 0.15))
                    let r = ImageRenderer(content: view)
                    r.scale = 3
                    if let img = r.uiImage, let png = img.pngData() { try? png.write(to: docs.appendingPathComponent("la-\(name)-\(lang).png")) }
                }
            }
            print("[live activity] snapshots in \(docs.path)")
        }
    }
    #endif

    @objc func isAvailable(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *) {
            call.resolve(["available": true, "enabled": ActivityAuthorizationInfo().areActivitiesEnabled, "env": Self.apnsEnv])
            return
        }
        #endif
        call.resolve(["available": false, "enabled": false])
    }

    #if canImport(ActivityKit)
    @available(iOS 16.2, *)
    private func state(_ call: CAPPluginCall) -> RecatActivityAttributes.ContentState {
        let s = call.getObject("state") ?? [:]
        return RecatActivityAttributes.ContentState(
            phase: (s["phase"] as? String) ?? "uploading",
            progress: min(1, max(0, (s["progress"] as? NSNumber)?.doubleValue ?? 0)),
            step: (s["step"] as? String) ?? "upload",
            etaEnd: (s["etaEnd"] as? NSNumber)?.doubleValue,
            queuePos: (s["queuePos"] as? NSNumber)?.intValue,
            part: (s["part"] as? NSNumber)?.intValue,
            parts: (s["parts"] as? NSNumber)?.intValue)
    }

    @available(iOS 16.2, *)
    private func find(_ id: String?) -> Activity<RecatActivityAttributes>? {
        let all = Activity<RecatActivityAttributes>.activities
        if let id = id, !id.isEmpty { return all.first { $0.id == id } }
        return all.last
    }

    @available(iOS 16.2, *)
    private func watch(_ a: Activity<RecatActivityAttributes>) {
        guard !watched.contains(a.id) else { return }
        watched.insert(a.id)
        Task { [weak self] in
            for await data in a.pushTokenUpdates {
                let token = data.map { String(format: "%02x", $0) }.joined()
                self?.notifyListeners("pushToken", data: ["activityId": a.id, "token": token, "env": Self.apnsEnv], retainUntilConsumed: true)
            }
        }
    }
    #endif

    @objc func start(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *) {
            guard ActivityAuthorizationInfo().areActivitiesEnabled else { call.resolve(["started": false, "reason": "disabled"]); return }
            let attrs = RecatActivityAttributes(title: String((call.getString("title") ?? "Your video").prefix(60)),
                                                lang: call.getString("lang") ?? "en", kind: call.getString("kind") ?? "recap")
            let content = ActivityContent(state: state(call), staleDate: nil)
            Task {
                // one video at a time: an older card (a video that ended while the app was closed) goes away
                for old in Activity<RecatActivityAttributes>.activities { await old.end(nil, dismissalPolicy: .immediate) }
                do {
                    let a = try Activity.request(attributes: attrs, content: content, pushType: .token)
                    self.watch(a)
                    call.resolve(["started": true, "activityId": a.id, "env": Self.apnsEnv])
                } catch {
                    call.resolve(["started": false, "reason": error.localizedDescription])
                }
            }
            return
        }
        #endif
        call.resolve(["started": false, "reason": "unsupported"])
    }

    @objc func update(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *) {
            guard let a = find(call.getString("activityId")) else { call.resolve(["updated": false]); return }
            let content = ActivityContent(state: state(call), staleDate: nil)
            Task { await a.update(content); call.resolve(["updated": true]) }
            return
        }
        #endif
        call.resolve(["updated": false])
    }

    @objc func end(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *) {
            let id = call.getString("activityId")
            let after = call.getDouble("dismissAfter") ?? 0
            let targets = (id == nil || id!.isEmpty) ? Activity<RecatActivityAttributes>.activities : [find(id)].compactMap { $0 }
            let content = call.getObject("state") == nil ? nil : ActivityContent(state: state(call), staleDate: nil)
            Task {
                for a in targets {
                    await a.end(content, dismissalPolicy: after > 0 ? .after(Date().addingTimeInterval(after)) : .immediate)
                }
                call.resolve(["ended": targets.count])
            }
            return
        }
        #endif
        call.resolve(["ended": 0])
    }

    @objc func current(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *), let a = Activity<RecatActivityAttributes>.activities.last, a.activityState == .active {
            call.resolve(["activityId": a.id, "phase": a.content.state.phase, "env": Self.apnsEnv])
            return
        }
        #endif
        call.resolve([:])
    }
}
