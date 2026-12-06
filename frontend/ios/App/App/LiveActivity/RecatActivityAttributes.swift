// Shared by the app (LiveActivityPlugin.swift starts / updates / ends it) and the widget extension (RecatLiveActivity draws it).
// The server pushes the same ContentState as JSON (backend/live_activity.py): keep the keys in step with it.
import Foundation
#if canImport(ActivityKit)
import ActivityKit

@available(iOS 16.1, *)
public struct RecatActivityAttributes: ActivityAttributes {
    public struct ContentState: Codable, Hashable {
        /// uploading | queued | working | device | done | failed | cancelled
        public var phase: String
        /// 0 ... 1, the whole video (upload counts as its own bar)
        public var progress: Double
        /// upload | queue | detect | translate | voice | fit | render | sound | device | parts | join | done | failed
        public var step: String
        /// expected end as UNIX seconds (nil = unknown / running late)
        public var etaEnd: Double?
        /// place in the waiting line while queued
        public var queuePos: Int?
        /// Pro Long video: the part being made now and how many there are
        public var part: Int?
        public var parts: Int?

        public init(phase: String, progress: Double, step: String, etaEnd: Double? = nil, queuePos: Int? = nil, part: Int? = nil, parts: Int? = nil) {
            self.phase = phase; self.progress = progress; self.step = step; self.etaEnd = etaEnd; self.queuePos = queuePos
            self.part = part; self.parts = parts
        }
    }

    /// what the user called the video (file name, shortened by the app)
    public var title: String
    /// "en" | "my": labels are drawn in the app's language
    public var lang: String
    /// recap | full | story | subtitles | edit | long
    public var kind: String

    public init(title: String, lang: String, kind: String) { self.title = title; self.lang = lang; self.kind = kind }
}
#endif
