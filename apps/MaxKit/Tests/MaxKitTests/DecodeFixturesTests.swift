import Foundation
import MaxKit
import XCTest

/// Decodes captured engine responses with this build's MaxKit.
///
/// The fixtures are captured from a seeded engine by
/// `engine/scripts/capture_decode_fixtures.py` and named in its
/// manifest with the type MaxClient decodes each route as. The same
/// file runs in three pairings: this build against its own engine,
/// the baseline tag's MaxKit against this engine's fixtures (the
/// harness is copied to the tag with the baseline-app marker),
/// and this build against the baseline engine's fixtures. A closed
/// enum fails on unknown values, as it would on the owner's devices.
///
/// The capture job sets `MAX_DECODE_FIXTURES_DIR` and
/// `MAX_DECODE_FIXTURES_REQUIRED=1`. Without them the test skips, so
/// a plain `swift test` needs no captured fixtures; with the
/// required flag a missing or empty manifest fails instead.
final class DecodeFixturesTests: XCTestCase {

    private struct Manifest: Decodable {
        struct Entry: Decodable {
            let name: String
            let file: String
            let route: String
            let swiftType: String
            let kind: String
            let source: String
            let status: Int

            enum CodingKeys: String, CodingKey {
                case name, file, route, kind, source, status
                case swiftType = "swift_type"
            }
        }

        let apiVersion: Int
        let entries: [Entry]
        let enumCoverage: [String: [String: String]]

        enum CodingKeys: String, CodingKey {
            case entries
            case apiVersion = "api_version"
            case enumCoverage = "enum_coverage"
        }
    }

    private struct StoppedRuns: Decodable {
        let stopped: [String]
    }

    // The secret-card, settings, conversation-change and browser
    // profile types arrived after the baseline tag, and this file is
    // copied into the baseline worktree, so it decodes their
    // fixtures as mirrors of the wire shape instead of the MaxKit
    // types. MaxKit's own tests pin the real decoders.
    private struct SecretRequestMirror: Decodable {
        let id: String
        let runID: String
        let label: String
        let reason: String
        let site: String
        let kind: String
        let status: String
        let entryRef: String?
        let createdAt: String
        let decidedAt: String?
        let decidedByDevice: Int?
        let decidedCredentialKind: String?
        let conversationID: String?

        enum CodingKeys: String, CodingKey {
            case id
            case runID = "run_id"
            case label
            case reason
            case site
            case kind
            case status
            case entryRef = "entry_ref"
            case createdAt = "created_at"
            case decidedAt = "decided_at"
            case decidedByDevice = "decided_by_device"
            case decidedCredentialKind = "decided_credential_kind"
            case conversationID = "conversation_id"
        }
    }

    // The test is copied into the stable MaxKit, which predates the Skills pilot.
    // The head's SkillClientTests exercise the real decoders.
    private struct SkillMirror: Decodable {
        let id: String
        let slug: String
        let revision: Int
        let title: String?
        let instructions: String?
    }

    private struct SkillProposalMirror: Decodable {
        let id: String
        let digest: String
        let slug: String?
        let title: String?
        let instructions: String?
        let status: String
        let skillID: String?

        enum CodingKeys: String, CodingKey {
            case id, digest, slug, title, instructions, status
            case skillID = "skill_id"
        }
    }

    private struct EngineSettingsMirror: Decodable {
        struct Values: Decodable {
            let claudeModel: String?
            let claudeEffort: String?

            enum CodingKeys: String, CodingKey {
                case claudeModel = "claude_model"
                case claudeEffort = "claude_effort"
            }
        }

        let values: Values
    }

    private struct ClaudeChoiceMirror: Decodable {
        let claudeModel: String
        let claudeEffort: String

        enum CodingKeys: String, CodingKey {
            case claudeModel = "claude_model"
            case claudeEffort = "claude_effort"
        }
    }

    private struct ConversationChangeMirror: Decodable {
        let changeToken: String

        enum CodingKeys: String, CodingKey {
            case changeToken = "change_token"
        }
    }

    private struct EngineSettingsSavedMirror: Decodable {
        let restartFollows: Bool
        let path: String

        enum CodingKeys: String, CodingKey {
            case restartFollows = "restart_follows"
            case path
        }
    }

    private struct ChromeImportMirror: Decodable {
        struct Copied: Decodable {
            let name: String
            let byteSize: Int

            enum CodingKeys: String, CodingKey {
                case name
                case byteSize = "byte_size"
            }
        }

        let sourceProfile: String
        let readableCookies: Int
        let copied: [Copied]
        let stagingLeft: String?

        enum CodingKeys: String, CodingKey {
            case copied
            case sourceProfile = "source_profile"
            case readableCookies = "readable_cookies"
            case stagingLeft = "staging_left"
        }
    }

    private struct SignInWindowMirror: Decodable {
        let opened: Bool
    }

    // The baseline MaxKit predates Teach. Its phase is closed in the current client.
    private struct BrowserTeachStateMirror: Decodable {
        enum Phase: String, Decodable {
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

    /// Mirrored: this file also compiles against older apps with no push models.
    private struct PushPreferencesMirror: Decodable {
        struct Preference: Decodable { let kind: String; let enabled: Bool; let locked: String? }
        let kinds: [Preference]
    }

    /// The location opt-in, mirrored here because this file also
    /// compiles against older apps that have no such model (task 460).
    private struct TurnLocationSettingMirror: Decodable {
        let enabled: Bool
    }

    #if MAX_DECODE_LEGACY_FEED_PROMPT
    // On tags without the type, still decode both prompt responses. Builds
    // with the feed card use MaxKit's real decoder in the same switch below.
    private struct FeedPrompt: Decodable {
        let prompt: String?
        let updatedAt: String?

        enum CodingKeys: String, CodingKey {
            case prompt
            case updatedAt = "updated_at"
        }
    }
    #endif

    /// Mirrored because this file also compiles against older apps with no
    /// provider model list (task 629).
    private struct ProviderModelMirror: Decodable {
        let id: String
        let displayName: String
        let efforts: [String]
        let hint: String

        enum CodingKeys: String, CodingKey {
            case id, efforts, hint
            case displayName = "display_name"
        }
    }

    private struct SchedulerHoldMirror: Decodable {
        let paused: Bool
        let updatedAt: String?

        enum CodingKeys: String, CodingKey {
            case paused
            case updatedAt = "updated_at"
        }
    }

    /// The privacy summary and erase answer, mirrored here because this file
    /// also compiles against older apps that have no privacy models.
    private struct PrivacySummaryMirror: Decodable {
        let conversations: Int
        let messages: Int
        let goals: Int
        let schedules: Int
        let pairedDevices: Int
        let memoryBytes: Int

        enum CodingKeys: String, CodingKey {
            case conversations, messages, goals, schedules
            case pairedDevices = "paired_devices"
            case memoryBytes = "memory_bytes"
        }
    }

    private struct EraseReportMirror: Decodable {
        let erased: Bool
        let removedRows: Int
        let removedPaths: Int
        let unpairedDevices: Int
        let failedPaths: [String]

        enum CodingKeys: String, CodingKey {
            case erased
            case removedRows = "removed_rows"
            case removedPaths = "removed_paths"
            case unpairedDevices = "unpaired_devices"
            case failedPaths = "failed_paths"
        }
    }

    private struct ChromeHistoryStatusMirror: Decodable {
        let consent: Bool
        let importedCount: Int
        let importedAt: String?

        enum CodingKeys: String, CodingKey {
            case consent
            case importedCount = "imported_count"
            case importedAt = "imported_at"
        }
    }

    private struct ChromeHistoryImportMirror: Decodable {
        let imported: Int
        let skippedNonWeb: Int
        let skippedTooOld: Int
        let skippedOverCap: Int
        let earliestVisitedAt: String?
        let latestVisitedAt: String?
        let importedAt: String

        enum CodingKeys: String, CodingKey {
            case imported
            case skippedNonWeb = "skipped_non_web"
            case skippedTooOld = "skipped_too_old"
            case skippedOverCap = "skipped_over_cap"
            case earliestVisitedAt = "earliest_visited_at"
            case latestVisitedAt = "latest_visited_at"
            case importedAt = "imported_at"
        }
    }

    // The run-steps route (task 539) arrived after the baseline tag;
    // its steps decode as MaxKit's own ToolStep, which the tag has.
    /// The Needs you list (task 334) postdates the baseline tag this
    /// file is copied into, so it decodes through a mirror of the wire
    /// shape: count, and one row per waiting item with its snake_case ids.
    private struct NeedsYouMirror: Decodable {
        struct Item: Decodable {
            let id: String
            let kind: String
            let runID: String
            let conversationID: String
            let title: String
            let since: String

            enum CodingKeys: String, CodingKey {
                case id, kind, title, since
                case runID = "run_id"
                case conversationID = "conversation_id"
            }
        }

        let count: Int
        let items: [Item]
    }

    /// The message draft action answer (task 866) postdates the baseline tag.
    private struct MessageDraftOutMirror: Decodable {
        let id: String
        let to: String
        let text: String
        let status: String
        let revision: String?
    }

    private struct RunStepsMirror: Decodable {
        struct Group: Decodable {
            let agent: Int
            let steps: [ToolStep]
        }

        let runID: String
        let groups: [Group]

        enum CodingKeys: String, CodingKey {
            case groups
            case runID = "run_id"
        }
    }

    // The library route (task 572) arrived after the baseline tag, so its
    // items decode as a mirror of the wire shape instead of MaxKit's
    // LibraryEntry. MaxKit's own tests pin the real decoder.
    private struct LibraryItemMirror: Decodable {
        let id: String
        let kind: String
        let source: String
        let name: String
        let contentType: String
        let size: Int
        let createdAt: String
        let conversationID: String?

        enum CodingKeys: String, CodingKey {
            case id, kind, source, name, size
            case contentType = "content_type"
            case createdAt = "created_at"
            case conversationID = "conversation_id"
        }
    }

    // The memory-changes route (task 545) arrived after the baseline
    // tag, so its page decodes as a mirror of the wire shape instead of
    // MaxKit's MemoryChangesPage. MaxKit's own tests pin the real decoder.
    private struct MemoryChangesMirror: Decodable {
        struct Change: Decodable {
            let id: Int
            let actor: String
            let op: String
            let section: String?
            let sectionBefore: String?
            let beforeText: String?
            let afterText: String?
            let source: String?
            let reason: String?
            let createdAt: String

            enum CodingKeys: String, CodingKey {
                case id, actor, op, section, source, reason
                case sectionBefore = "section_before"
                case beforeText = "before_text"
                case afterText = "after_text"
                case createdAt = "created_at"
            }
        }

        let changes: [Change]
        let nextBefore: Int?

        enum CodingKeys: String, CodingKey {
            case changes
            case nextBefore = "next_before"
        }
    }

    func testEveryCapturedFixtureDecodes() throws {
        let environment = ProcessInfo.processInfo.environment
        let app: DecodeFixtureApp = environment["MAX_DECODE_FIXTURES_BASELINE_APP"] == "1" ? .baseline : .current
        guard let directory = environment["MAX_DECODE_FIXTURES_DIR"] else {
            if environment["MAX_DECODE_FIXTURES_REQUIRED"] == "1" {
                XCTFail("MAX_DECODE_FIXTURES_REQUIRED is set but no fixtures directory is")
            } else {
                throw XCTSkip("no captured decode fixtures; the capture job provides them")
            }
            return
        }
        let root = URL(fileURLWithPath: directory)
        let manifest = try JSONDecoder().decode(
            Manifest.self,
            from: Data(contentsOf: root.appendingPathComponent("manifest.json"))
        )
        XCTAssertFalse(manifest.entries.isEmpty, "the fixture manifest is empty")
        XCTAssertFalse(manifest.enumCoverage.isEmpty, "the manifest names no enum coverage")
        let names = Set(manifest.entries.map(\.name))
        for (slot, carried) in manifest.enumCoverage {
            for (value, fixture) in carried {
                XCTAssertTrue(
                    names.contains(fixture),
                    "\(slot)=\(value) names fixture \(fixture), which the manifest lacks"
                )
            }
        }
        for entry in manifest.entries {
            let data = try Data(contentsOf: root.appendingPathComponent(entry.file))
            do {
                try check(entry, data, app: app)
            } catch {
                XCTFail(
                    "\(entry.name) (\(entry.route), \(entry.source)) does not decode "
                        + "as \(entry.swiftType): \(error)"
                )
            }
        }
    }

    /// The update-needed behaviour for a pairing whose API versions
    /// differ: the app names the side to update instead of decoding
    /// a contract it does not speak. Active pairings share a version
    /// and decode every fixture above; this table is what a
    /// mismatched pairing is checked against.
    func testAMismatchedPairingAsksForTheRightUpdate() {
        let current = ClientVersion.current.apiVersion
        let newer = VersionOut(apiVersion: current + 1, engineVersion: "fixture")
        let older = VersionOut(apiVersion: current - 1, engineVersion: "fixture")
        XCTAssertEqual(compatibility(server: newer, client: .current), .updateApp)
        XCTAssertEqual(updateSide(compatibility(server: newer, client: .current)), .app)
        XCTAssertEqual(compatibility(server: older, client: .current), .updateMac)
        XCTAssertEqual(updateSide(compatibility(server: older, client: .current)), .mac)
        XCTAssertEqual(ownerFacingFailure(forStatus: 426), .updateNeeded)
    }

    func testAnUnknownErrorKeepsEngineTextVerbatim() {
        assertUnknownRunErrorFallback()
    }

    private func check(_ entry: Manifest.Entry, _ data: Data, app: DecodeFixtureApp) throws {
        switch entry.kind {
        case "json":
            try decode(entry.swiftType, data)
        case "void":
            XCTAssertTrue((200..<300).contains(entry.status), "\(entry.name) answered \(entry.status)")
        case "bytes":
            // An attachment read: the stored file itself, which the
            // client takes as `Data` and the bubble decodes as a
            // picture. Empty bytes would draw nothing.
            XCTAssertEqual(entry.status, 200, "\(entry.name) answered \(entry.status)")
            XCTAssertFalse(data.isEmpty, "\(entry.name) captured no bytes")
        case "sse":
            try checkEventStream(data)
        case "event":
            _ = try JSONDecoder().decode(RunEvent.self, from: data)
        case "run_error":
            let failure = try JSONDecoder().decode(MessageFailureOut.self, from: data)
            assertRunErrorCopy(failure, fixture: entry.name, app: app)
        case "run_error_decode_only":
            _ = try JSONDecoder().decode(MessageFailureOut.self, from: data)
        case "http_error":
            try checkPolicyError(entry, data)
        case "update_needed":
            XCTAssertEqual(entry.status, 426)
            XCTAssertEqual(ownerFacingFailure(forStatus: entry.status), .updateNeeded)
        default:
            XCTFail("\(entry.name) has unknown fixture kind \(entry.kind)")
        }
    }

    private func checkEventStream(_ data: Data) throws {
        let text = String(decoding: data, as: UTF8.self)
        var decoded = 0
        for line in text.split(separator: "\n") where line.hasPrefix("data:") {
            let payload = Data(line.dropFirst("data:".count).utf8)
            do {
                _ = try JSONDecoder().decode(RunEvent.self, from: payload)
                decoded += 1
            } catch let error as RunEventDecodingError {
                // An event type this build does not know is skipped
                // by the stream, as the client skips it.
                if case .unknownType = error { continue }
                throw error
            }
        }
        XCTAssertGreaterThan(decoded, 0, "the captured event stream decoded no event")
    }

    private func checkPolicyError(_ entry: Manifest.Entry, _ data: Data) throws {
        struct Envelope: Decodable {
            struct Detail: Decodable {
                let code: String
                let error: String
            }
            let detail: Detail
        }
        let envelope = try JSONDecoder().decode(Envelope.self, from: data)
        let failure = PolicyFailure(
            statusCode: entry.status, code: envelope.detail.code,
            message: envelope.detail.error
        )
        XCTAssertNotEqual(
            failure.reason, .unexpected,
            "\(entry.name) code \(envelope.detail.code) is not a reason the app formats"
        )
    }

    private func decode(_ swiftType: String, _ data: Data) throws {
        let decoder = JSONDecoder()
        switch swiftType {
        case "HealthOut": _ = try decoder.decode(HealthOut.self, from: data)
        case "VersionOut": _ = try decoder.decode(VersionOut.self, from: data)
        case "Permissions": _ = try decoder.decode(Permissions.self, from: data)
        case "ConversationOut": _ = try decoder.decode(ConversationOut.self, from: data)
        case "[ConversationOut]": _ = try decoder.decode([ConversationOut].self, from: data)
        case "[MessageOut]": _ = try decoder.decode([MessageOut].self, from: data)
        case "CreatedRun": _ = try decoder.decode(CreatedRun.self, from: data)
        case "[Approval]": _ = try decoder.decode([Approval].self, from: data)
        case "Approval": _ = try decoder.decode(Approval.self, from: data)
        case "[Goal]": _ = try decoder.decode([Goal].self, from: data)
        case "Goal": _ = try decoder.decode(Goal.self, from: data)
        case "[Schedule]": _ = try decoder.decode([Schedule].self, from: data)
        case "Schedule": _ = try decoder.decode(Schedule.self, from: data)
        case "[ActivityItem]": _ = try decoder.decode([ActivityItem].self, from: data)
        case "[FeedItem]": _ = try decoder.decode([FeedItem].self, from: data)
        case "FeedPrompt": _ = try decoder.decode(FeedPrompt.self, from: data)
        case "[Idea]": _ = try decoder.decode([Idea].self, from: data)
        case "MemoryDocument": _ = try decoder.decode(MemoryDocument.self, from: data)
        case "[ActiveRun]": _ = try decoder.decode([ActiveRun].self, from: data)
        case "StoppedRuns": _ = try decoder.decode(StoppedRuns.self, from: data)
        case "PermissionPolicy": _ = try decoder.decode(PermissionPolicy.self, from: data)
        case "PolicyChallenge": _ = try decoder.decode(PolicyChallenge.self, from: data)
        case "PairingCode": _ = try decoder.decode(PairingCode.self, from: data)
        case "[PendingDevice]": _ = try decoder.decode([PendingDevice].self, from: data)
        case "[Device]": _ = try decoder.decode([Device].self, from: data)
        case "[SecretRequest]": _ = try decoder.decode([SecretRequestMirror].self, from: data)
        case "SecretRequest": _ = try decoder.decode(SecretRequestMirror.self, from: data)
        case "[SkillSummary]": _ = try decoder.decode([SkillMirror].self, from: data)
        case "SkillDetails": _ = try decoder.decode(SkillMirror.self, from: data)
        case "SkillProposal": _ = try decoder.decode(SkillProposalMirror.self, from: data)
        case "EngineSettingsOut": _ = try decoder.decode(EngineSettingsMirror.self, from: data)
        case "ClaudeChoiceOut": _ = try decoder.decode(ClaudeChoiceMirror.self, from: data)
        case "ConversationChangeOut":
            _ = try decoder.decode(ConversationChangeMirror.self, from: data)
        case "EngineSettingsSaved":
            _ = try decoder.decode(EngineSettingsSavedMirror.self, from: data)
        case "DailyIdeaNotificationSettings":
            _ = try decoder.decode(DailyIdeaNotificationSettings.self, from: data)
        case "SchedulerHold": _ = try decoder.decode(SchedulerHoldMirror.self, from: data)
        case "InstantCommands": _ = try decoder.decode(InstantCommands.self, from: data)
        case "ScheduleRunStart": _ = try decoder.decode(ScheduleRunStart.self, from: data)
        case "[ScheduleRun]": _ = try decoder.decode([ScheduleRun].self, from: data)
        case "[ProviderModel]": _ = try decoder.decode([ProviderModelMirror].self, from: data)
        case "TurnLocationSetting":
            _ = try decoder.decode(TurnLocationSettingMirror.self, from: data)
        case "PrivacySummary": _ = try decoder.decode(PrivacySummaryMirror.self, from: data)
        case "EraseReport": _ = try decoder.decode(EraseReportMirror.self, from: data)
        case "ChromeHistoryStatus":
            _ = try decoder.decode(ChromeHistoryStatusMirror.self, from: data)
        case "ChromeHistoryImport":
            _ = try decoder.decode(ChromeHistoryImportMirror.self, from: data)
        case "RunSteps": _ = try decoder.decode(RunStepsMirror.self, from: data)
        case "ChromeImportResult": _ = try decoder.decode(ChromeImportMirror.self, from: data)
        case "SignInWindowResult": _ = try decoder.decode(SignInWindowMirror.self, from: data)
        case "[LibraryItem]": _ = try decoder.decode([LibraryItemMirror].self, from: data)
        case "MessageDraftOut": _ = try decoder.decode(MessageDraftOutMirror.self, from: data)
        case "MemoryChangesPage": _ = try decoder.decode(MemoryChangesMirror.self, from: data)
        case "BrowserTeachState": _ = try decoder.decode(BrowserTeachStateMirror.self, from: data)
        case "PushPreferences": _ = try decoder.decode(PushPreferencesMirror.self, from: data)
        case "NeedsYouList": _ = try decoder.decode(NeedsYouMirror.self, from: data)
        default: XCTFail("no decode case for \(swiftType); add one beside the route table row")
        }
    }
}
