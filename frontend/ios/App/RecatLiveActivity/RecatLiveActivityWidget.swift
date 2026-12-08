// Lock screen + Dynamic Island card for the video being made (owner, 2026-12-06). Recat look: deep purple night, violet -> blush progress,
// popcorn yellow when the video is ready, the cat mascot. Data: RecatActivityAttributes (shared with the app, pushed by the server).
import ActivityKit
import SwiftUI
import WidgetKit

// MARK: - Recat palette (frontend/tailwind.config.js)
private extension Color {
    init(hex: UInt32, _ a: Double = 1) {
        self.init(.sRGB, red: Double((hex >> 16) & 0xFF) / 255, green: Double((hex >> 8) & 0xFF) / 255, blue: Double(hex & 0xFF) / 255, opacity: a)
    }
    static let violet = Color(hex: 0x8B5CF6)
    static let lavender = Color(hex: 0xC4A6FF)
    static let blush = Color(hex: 0xFFB6D9)
    static let popcorn = Color(hex: 0xFFD976)
    static let night = Color(hex: 0x1C0B38)
    static let dusk = Color(hex: 0x3A1A6E)
}

// MARK: - texts (English + Burmese; Burmese AI-written, needs a native read)
@available(iOS 16.2, *)
private struct L {
    let my: Bool
    init(_ lang: String) { my = lang == "my" }
    func t(_ en: String, _ mm: String) -> String { my ? mm : en }

    func headline(_ s: RecatActivityAttributes.ContentState, kind: String = "recap") -> String {
        if s.phase == "working" && kind == "edit" { return t("Applying your edits", "ပြင်ဆင်ချက်များ ထည့်နေပါသည်") }
        if s.phase == "working" && kind == "long" { return t("Making your long video", "ဗီဒီယိုရှည် ဖန်တီးနေပါသည်") }
        switch s.phase {
        case "uploading": return t("Uploading your video", "ဗီဒီယို တင်နေပါသည်")
        case "queued": return t("Waiting in line", "တန်းစီ စောင့်နေပါသည်")
        case "device": return t("Almost there: open Recat", "နီးပါပြီ - Recat ကိုဖွင့်ပါ")
        case "done": return t("Your video is ready!", "ဗီဒီယို အသင့်ဖြစ်ပါပြီ!")
        case "failed": return t("We couldn't finish this one", "ဒီဗီဒီယိုကို မပြီးစီးနိုင်ပါ")
        case "cancelled": return t("Cancelled", "ပယ်ဖျက်လိုက်ပါပြီ")
        default: return t("Making your video", "ဗီဒီယို ဖန်တီးနေပါသည်")
        }
    }

    func step(_ s: RecatActivityAttributes.ContentState) -> String {
        switch s.step {
        case "prepare": return t("Getting the video ready", "ဗီဒီယိုကို ပြင်ဆင်နေသည်")
        case "upload": return t("Sending to the studio", "စတူဒီယိုသို့ ပို့နေသည်")
        case "queue": return s.queuePos.map { t("You are #\($0) in line", "တန်းစီ နံပါတ် \($0)") } ?? t("Starting soon", "မကြာမီ စပါမည်")
        case "detect": return t("Watching the video", "ဗီဒီယိုကို ကြည့်နေသည်")
        case "translate": return t("Translating to Burmese", "မြန်မာလို ဘာသာပြန်နေသည်")
        case "voice": return t("Recording the voice-over", "အသံသွင်းနေသည်")
        case "fit": return t("Fitting the script", "စာသားကို ညှိနေသည်")
        case "render": return t("Rendering the picture", "ရုပ်ထွက်ကို ပြုလုပ်နေသည်")
        case "sound": return t("Mixing the sound", "အသံကို ရောစပ်နေသည်")
        case "device": return t("Tap to finish on this phone", "ဤဖုန်းတွင် အပြီးသတ်ရန် နှိပ်ပါ")
        case "parts":
            if let p = s.part, let n = s.parts { return t("Part \(p) of \(n)", "အပိုင်း \(p) / \(n)") }
            return t("Making the parts", "အပိုင်းများ ပြုလုပ်နေသည်")
        case "join": return t("Joining the parts", "အပိုင်းများ ဆက်နေသည်")
        case "done": return t("Tap to watch it", "ကြည့်ရန် နှိပ်ပါ")
        case "failed": return t("Open Recat to see why", "အကြောင်းရင်းကို Recat တွင် ကြည့်ပါ")
        default: return t("Working on it", "လုပ်ဆောင်နေသည်")
        }
    }

    var stages: [String] { [t("Upload", "တင်"), t("Translate", "ဘာသာပြန်"), t("Voice", "အသံ"), t("Render", "ပြုလုပ်")] }
    var left: String { t("left", "ကျန်") }
}

@available(iOS 16.2, *)
private func milestone(_ s: RecatActivityAttributes.ContentState) -> Int {
    switch s.step {
    case "prepare", "upload": return 0
    case "queue", "detect", "translate": return 1
    case "voice", "fit": return 2
    case "render", "sound", "device", "join": return 3
    case "parts": return 2
    case "done": return 4
    default: return 1
    }
}

@available(iOS 16.2, *)
private func accent(_ s: RecatActivityAttributes.ContentState) -> LinearGradient {
    switch s.phase {
    case "done": return LinearGradient(colors: [.blush, .popcorn], startPoint: .leading, endPoint: .trailing)
    case "failed", "cancelled": return LinearGradient(colors: [Color.white.opacity(0.35), Color.white.opacity(0.2)], startPoint: .leading, endPoint: .trailing)
    default: return LinearGradient(colors: [.violet, .lavender, .blush], startPoint: .leading, endPoint: .trailing)
    }
}

@available(iOS 16.2, *)
private func pct(_ s: RecatActivityAttributes.ContentState) -> Int { s.phase == "done" ? 100 : Int((s.progress * 100).rounded()) }

@available(iOS 16.2, *)
private func etaDate(_ s: RecatActivityAttributes.ContentState) -> Date? {
    guard let e = s.etaEnd, ["working", "device"].contains(s.phase) else { return nil }
    let d = Date(timeIntervalSince1970: e)
    return d > Date().addingTimeInterval(5) ? d : nil
}

// MARK: - pieces
@available(iOS 16.2, *)
private struct CatAvatar: View {
    let state: RecatActivityAttributes.ContentState
    var size: CGFloat = 52
    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            Image("RecatCat").resizable().scaledToFit()
                .padding(size * 0.08)
                .frame(width: size, height: size)
                .background(Circle().fill(LinearGradient(colors: [Color.white.opacity(0.16), Color.white.opacity(0.04)], startPoint: .top, endPoint: .bottom)))
                .overlay(Circle().strokeBorder(accent(state), lineWidth: size * 0.05))
                .shadow(color: (state.phase == "done" ? Color.popcorn : Color.violet).opacity(0.55), radius: size * 0.18)
            if state.phase == "done" {
                Image(systemName: "checkmark").font(.system(size: size * 0.2, weight: .black)).foregroundColor(.night)
                    .frame(width: size * 0.36, height: size * 0.36).background(Circle().fill(Color.popcorn))
                    .overlay(Circle().strokeBorder(Color.night, lineWidth: 2))
            } else if state.phase == "failed" {
                Image(systemName: "exclamationmark").font(.system(size: size * 0.2, weight: .black)).foregroundColor(.night)
                    .frame(width: size * 0.36, height: size * 0.36).background(Circle().fill(Color.blush))
                    .overlay(Circle().strokeBorder(Color.night, lineWidth: 2))
            }
        }
    }
}

@available(iOS 16.2, *)
private struct GlowBar: View {
    let state: RecatActivityAttributes.ContentState
    var height: CGFloat = 10
    var body: some View {
        GeometryReader { g in
            let p = CGFloat(state.phase == "done" ? 1 : max(0.04, min(1, state.progress)))
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.12))
                Capsule().fill(accent(state)).frame(width: g.size.width * p)
                    .shadow(color: Color.blush.opacity(0.6), radius: 6)
                if state.phase != "done" && state.phase != "failed" {
                    Circle().fill(Color.white).frame(width: height * 0.55, height: height * 0.55)
                        .shadow(color: .white, radius: 4)
                        .offset(x: max(0, g.size.width * p - height * 0.8))
                }
            }
        }
        .frame(height: height)
    }
}

@available(iOS 16.2, *)
private struct Ring: View {
    let state: RecatActivityAttributes.ContentState
    var size: CGFloat = 20
    var body: some View {
        // the stroke is drawn INSIDE the frame (inset by half its width): a plain stroke spills half outside and the Dynamic Island cut it off
        ZStack {
            Circle().inset(by: size * 0.08).stroke(Color.white.opacity(0.32), lineWidth: size * 0.16)
            Circle().inset(by: size * 0.08).trim(from: 0, to: state.phase == "done" ? 1 : max(0.04, state.progress))
                .stroke(AngularGradient(colors: state.phase == "done" ? [.blush, .popcorn, .blush] : [.violet, .lavender, .blush, .violet], center: .center),
                        style: StrokeStyle(lineWidth: size * 0.16, lineCap: .round))
                .rotationEffect(.degrees(-90))
            if state.phase == "done" {
                Image(systemName: "checkmark").font(.system(size: size * 0.42, weight: .black)).foregroundColor(.popcorn)
            }
        }
        .frame(width: size, height: size)
    }
}

@available(iOS 16.2, *)
private struct Stages: View {
    let state: RecatActivityAttributes.ContentState
    let l: L
    var body: some View {
        if let n = state.parts, n > 1 {
            partDots(n)
        } else {
            stageDots
        }
    }

    /// Long video: one pill per part (done = gradient, now = white, waiting = faint), "n/N" after them
    private func partDots(_ n: Int) -> some View {
        let now = state.phase == "done" ? n + 1 : (state.step == "join" ? n + 1 : (state.part ?? 1))
        return HStack(spacing: 4) {
            ForEach(1...min(n, 12), id: \.self) { i in
                Capsule().fill(i < now ? AnyShapeStyle(accent(state)) : (i == now ? AnyShapeStyle(Color.white) : AnyShapeStyle(Color.white.opacity(0.22))))
                    .frame(width: i == now ? 16 : 9, height: 6)
            }
            Text(state.step == "join" ? l.t("joining", "ဆက်နေ") : "\(min(state.part ?? n, n))/\(n)")
                .font(.system(size: 10, weight: .bold, design: .rounded)).foregroundColor(.lavender)
        }
    }

    private static let icons = ["arrow.up", "character.bubble", "mic.fill", "film"]

    private var stageDots: some View {
        let now = milestone(state)
        return HStack(spacing: 6) {
            ForEach(0..<l.stages.count, id: \.self) { i in
                HStack(spacing: 3) {
                    ZStack {
                        Circle().fill(i < now ? AnyShapeStyle(accent(state)) : (i == now ? AnyShapeStyle(Color.white) : AnyShapeStyle(Color.white.opacity(0.12))))
                        Image(systemName: Self.icons[i]).font(.system(size: 8, weight: .bold))
                            .foregroundColor(i < now ? .white : (i == now ? .violet : Color.lavender.opacity(0.5)))
                    }
                    .frame(width: 16, height: 16)
                    Text(l.stages[i]).font(.system(size: 10, weight: i == now ? .bold : .medium, design: .rounded))
                        .foregroundColor(i == now ? .white : Color.lavender.opacity(i < now ? 0.9 : 0.5))
                        .lineLimit(1)
                }
            }
        }
    }
}

@available(iOS 16.2, *)
private struct EtaLabel: View {
    let state: RecatActivityAttributes.ContentState
    let l: L
    var body: some View {
        if let end = etaDate(state) {
            HStack(spacing: 3) {
                Image(systemName: "timer").font(.system(size: 10, weight: .semibold))
                Text(timerInterval: Date()...end, countsDown: true).monospacedDigit().multilineTextAlignment(.trailing).frame(width: 40, alignment: .trailing)
                Text(l.left)
            }
            .font(.system(size: 11, weight: .semibold, design: .rounded)).foregroundColor(.lavender)
        }
    }
}

@available(iOS 16.2, *)
private struct Percent: View {
    let state: RecatActivityAttributes.ContentState
    var size: CGFloat = 26
    var body: some View {
        Group {
            if state.phase == "done" {
                Text("🍿").font(.system(size: size * 0.9))
            } else if state.phase == "failed" || state.phase == "cancelled" {
                EmptyView()
            } else if state.phase == "queued" {
                Text(state.queuePos.map { "#\($0)" } ?? "…").font(.system(size: size, weight: .heavy, design: .rounded))
                    .foregroundStyle(LinearGradient(colors: [.white, .blush], startPoint: .top, endPoint: .bottom))
            } else {
                HStack(alignment: .firstTextBaseline, spacing: 1) {
                    Text("\(pct(state))").font(.system(size: size, weight: .heavy, design: .rounded)).monospacedDigit()
                    Text("%").font(.system(size: size * 0.5, weight: .bold, design: .rounded))
                }
                .foregroundStyle(LinearGradient(colors: [.white, .blush], startPoint: .top, endPoint: .bottom))
            }
        }
    }
}

// MARK: - lock screen / banner
@available(iOS 16.2, *)
struct RecatLockScreenView: View {
    let attributes: RecatActivityAttributes
    let state: RecatActivityAttributes.ContentState
    var body: some View {
        let s = state
        let l = L(attributes.lang)
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 12) {
                CatAvatar(state: s, size: 50)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        HStack(spacing: 3) {
                            Text("RECAT").foregroundColor(.white)
                            Text("STUDIO").foregroundColor(.popcorn)
                        }
                        .font(.system(size: 10, weight: .heavy, design: .rounded)).tracking(1.6).fixedSize()
                        Text(attributes.title).font(.system(size: 10, weight: .medium, design: .rounded))
                            .foregroundColor(.white.opacity(0.5)).lineLimit(1)
                    }
                    Text(l.headline(s, kind: attributes.kind)).font(.system(size: 16, weight: .bold, design: .rounded)).foregroundColor(.white).lineLimit(1)
                    Text(l.step(s)).font(.system(size: 12, weight: .medium, design: .rounded)).foregroundColor(.lavender).lineLimit(1)
                }
                Spacer(minLength: 4)
                Percent(state: s, size: 28)
            }
            GlowBar(state: s, height: 9)
            HStack {
                Stages(state: s, l: l)
                Spacer(minLength: 4)
                EtaLabel(state: s, l: l)
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 14)
        .background(
            ZStack {
                LinearGradient(colors: [.night, .dusk], startPoint: .topLeading, endPoint: .bottomTrailing)
                Circle().fill(Color.violet.opacity(0.35)).frame(width: 160).blur(radius: 50).offset(x: -120, y: -40)
                Circle().fill((s.phase == "done" ? Color.popcorn : Color.blush).opacity(0.22)).frame(width: 140).blur(radius: 50).offset(x: 140, y: 50)
            }
        )
    }
}

// MARK: - widget
@available(iOS 16.2, *)
struct RecatLiveActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: RecatActivityAttributes.self) { context in
            RecatLockScreenView(attributes: context.attributes, state: context.state)
                .activityBackgroundTint(Color.night)
                .activitySystemActionForegroundColor(Color.lavender)
        } dynamicIsland: { context in
            let s = context.state
            let l = L(context.attributes.lang)
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    CatAvatar(state: s, size: 46).padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Percent(state: s, size: 26).padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.center) {
                    VStack(spacing: 2) {
                        Text(l.headline(s, kind: context.attributes.kind)).font(.system(size: 15, weight: .bold, design: .rounded)).foregroundColor(.white).lineLimit(1)
                        Text(l.step(s)).font(.system(size: 12, weight: .medium, design: .rounded)).foregroundColor(.lavender).lineLimit(1)
                    }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(spacing: 7) {
                        GlowBar(state: s, height: 8)
                        HStack {
                            Text(context.attributes.title).font(.system(size: 11, weight: .medium, design: .rounded))
                                .foregroundColor(.white.opacity(0.7)).lineLimit(1)
                            Spacer(minLength: 4)
                            EtaLabel(state: s, l: l)
                        }
                    }
                    .padding(.horizontal, 6).padding(.top, 2)
                }
            } compactLeading: {
                Image("RecatCat").resizable().scaledToFit().frame(width: 22, height: 22)
                    .clipShape(Circle())
            } compactTrailing: {
                // owner, 2026-12-08: the ring looked cut off on the left: smaller, with room on both sides, and the percent shown for every
                // running phase (device too), so the empty part of the ring is never the only thing on the right
                if ["working", "uploading", "device"].contains(s.phase) {
                    HStack(spacing: 4) {
                        Text("\(pct(s))%").font(.system(size: 12, weight: .heavy, design: .rounded)).monospacedDigit().foregroundColor(.lavender)
                        Ring(state: s, size: 15)
                    }
                    .padding(.leading, 4).padding(.trailing, 2)
                } else {
                    Ring(state: s, size: 16).padding(.leading, 6).padding(.trailing, 2)
                }
            } minimal: {
                Ring(state: s, size: 18)
            }
            .keylineTint(.violet)
        }
    }
}
