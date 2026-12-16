import ActivityKit
import Foundation

/// The Live Activity for one Max run (task 617), compiled into both MaxIOS
/// and the widget extension. The shape mirrors the engine contract exactly:
/// attributes carry ids only; the content state carries a phase, a step
/// count and, while asking, what the run waits for — never any text.
nonisolated public struct MaxRunActivityAttributes: ActivityAttributes, Hashable, Sendable {
    public var runID: String
    public var conversationID: String

    public init(runID: String, conversationID: String) {
        self.runID = runID
        self.conversationID = conversationID
    }
    enum CodingKeys: String, CodingKey { case runID, conversationID }

    /// What the activity shows now, as the engine derives it.
    nonisolated public struct ContentState: Codable, Hashable, Sendable {
        public var phase: Phase
        public var stepCount: Int
        /// Present exactly while `phase` is `.asking`.
        public var askKind: AskKind?

        public init(phase: Phase, stepCount: Int, askKind: AskKind? = nil) {
            self.phase = phase
            self.stepCount = stepCount
            self.askKind = phase == .asking ? askKind : nil
        }

        enum CodingKeys: String, CodingKey { case phase, stepCount, askKind }

        /// Open decoding: an unknown phase or ask kind from a newer engine
        /// renders as working (or a plain asking), never a failed update.
        public init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            let phase = try container.decodeIfPresent(String.self, forKey: .phase)
            self.phase = phase.flatMap(Phase.init(rawValue:)) ?? .working
            stepCount = try container.decodeIfPresent(Int.self, forKey: .stepCount) ?? 0
            let askKind = try container.decodeIfPresent(String.self, forKey: .askKind)
            self.askKind = self.phase == .asking ? askKind.flatMap(AskKind.init(rawValue:)) : nil
        }
    }

    nonisolated public enum Phase: String, Codable, Hashable, Sendable {
        case starting, working, asking, done, failed, stopped
    }

    nonisolated public enum AskKind: String, Codable, Hashable, Sendable {
        case approval, secret
    }
}
