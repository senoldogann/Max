import Foundation
import XCTest

struct ReplyTimingFixture: Decodable {
    struct Sample: Decodable {
        let chatID: String
        let title: String
        let historyKey: String
        let mode: String
        let repetition: Int
    }

    let scenario: String
    let replyKey: String
    let reduceMotion: Bool
    let samples: [Sample]
}

struct ReplyTimingMetrics: Encodable {
    let schema = 1
    let sampleMethod = "app-snapshot"
    let platform: String
    let destination: String
    let scenario: String
    let mode: String
    let repetition: Int
    let reduceMotion: Bool
    let contentSize: String
    let windowWidth: Double
    let windowHeight: Double
    let viewportWidthAtSend: Double
    let viewportHeightAtSend: Double
    let commit: String
    let sentAt: Date
    var sendCommandReturnedMS: Int?
    var firstStatusInViewportMS: Int?
    var firstAcknowledgmentInViewportMS: Int?
    var firstCompletedPartAXMS: Int?
    var firstCompletedPartInViewportMS: Int?
    var lastCompletedPartAXMS: Int?
    var lastCompletedPartInViewportMS: Int?
    var engineCompletionObservedMS: Int?
    var replyPartCountObserved = 0
    var statusInsertionsObserved = 0
    var approvalInsertionsObserved = 0
    var approvalFirstAXMS: Int?
    var approvalFirstInViewportMS: Int?
    var approvalClickMS: Int?
    var anchorMaxShiftPoints: Double?
    var anchorDisappeared = false
    var deliberateJumpMS: Int?
    var finalPartSeenAfterJumpMS: Int?
    var finalPartCountAfterJump: Int?
    var maxSampleGapMS = 0
    var unavailableSampleTicks = 0
    var emptyPartSampleTicks = 0
    var finishReason = "not sampled"

    func attach() throws {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let payload = try encoder.encode(self)
        let motion = reduceMotion ? "reduce-motion" : "normal-motion"
        XCTContext.runActivity(named: "Reply timing \(scenario) \(mode) \(repetition)") { activity in
            let attachment = XCTAttachment(data: payload, uniformTypeIdentifier: "public.json")
            attachment.name = "reply-timing-\(platform)-\(scenario)-\(mode)-\(repetition)-\(motion)"
            attachment.lifetime = .keepAlways
            activity.add(attachment)
        }
    }
}

struct ReplyTimingEngine {
    struct Message: Decodable {
        let role: String
        let text: String
        let runState: String?
    }

    private let token: String
    private let base: URL

    @MainActor
    init(dataDirectory: String) throws {
        let path = URL(fileURLWithPath: dataDirectory).appendingPathComponent("local-device-token")
        token = try String(contentsOf: path, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        base = E2EHarness.engineURL
    }

    func completed(chatID: String, replyKey: String) async throws -> Bool {
        let url = base.appendingPathComponent("v1/conversations/\(chatID)/messages")
        var request = URLRequest(url: url, timeoutInterval: 3)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(MaxdAPI.version, forHTTPHeaderField: MaxdAPI.versionHeader)
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode
        guard status == 200 else { throw Failure.unexpectedStatus(status ?? 0) }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        let messages = try decoder.decode([Message].self, from: data)
        if messages.last(where: { $0.role == "user" })?.runState == "error" {
            throw Failure.fixtureRunFailed
        }
        return messages.contains { $0.role == "assistant" && $0.text.hasPrefix(replyKey) }
    }

    enum Failure: Error {
        case unexpectedStatus(Int)
        case fixtureRunFailed
    }
}
