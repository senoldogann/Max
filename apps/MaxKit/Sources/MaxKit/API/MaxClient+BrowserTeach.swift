import Foundation

/// Only neutral lesson state is shared with the paired phone (task 551).
public struct BrowserTeachState: Decodable, Equatable, Sendable {
    enum Phase: String, Decodable, Sendable {
        case recording, review, unsupported
    }

    let phase: Phase?
    let lessonID: String?
    let steps: Int
    let issue: String?
    let review: [String]

    enum CodingKeys: String, CodingKey {
        case phase, steps, issue, review
        case lessonID = "lesson_id"
    }
}

private struct BrowserTeachLesson: Encodable {
    let lessonID: String

    enum CodingKeys: String, CodingKey {
        case lessonID = "lesson_id"
    }
}

private struct BrowserTeachSave: Encodable {
    let lessonID: String
    let name: String

    enum CodingKeys: String, CodingKey {
        case lessonID = "lesson_id"
        case name
    }
}

extension MaxClient {
    func browserTeachState() async throws -> BrowserTeachState {
        try await perform(.get, path: "v1/browser-teach")
    }

    func startBrowserTeach() async throws -> BrowserTeachState {
        try await perform(.post, path: "v1/browser-teach/start")
    }

    func stopBrowserTeach(lessonID: String) async throws -> BrowserTeachState {
        try await perform(.post, path: "v1/browser-teach/stop", body: BrowserTeachLesson(lessonID: lessonID))
    }

    func discardBrowserTeach(lessonID: String) async throws -> BrowserTeachState {
        try await perform(.post, path: "v1/browser-teach/discard", body: BrowserTeachLesson(lessonID: lessonID))
    }

    func saveBrowserTeach(lessonID: String, name: String) async throws -> BrowserTeachState {
        try await perform(
            .post, path: "v1/browser-teach/save", body: BrowserTeachSave(lessonID: lessonID, name: name)
        )
    }
}
