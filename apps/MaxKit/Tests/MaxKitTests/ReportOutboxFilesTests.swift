import Foundation
import XCTest
@testable import MaxKit

/// The files of one entry: the order a delivered entry is removed in,
/// where a failed removal stops, and what a flush pass does with the
/// files an interrupted write or delete left behind.
final class ReportOutboxFilesTests: ReportOutboxTestCase {

    /// A delete that stopped after the report file was gone leaves the
    /// screenshot and the state file with no entry to belong to. The
    /// next flush pass sweeps them: no PUT, nothing on disk.
    func testLeftoversOfAnInterruptedDeleteAreSweptOnFlush() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        _ = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )
        try FileManager.default.removeItem(
            at: directory.appendingPathComponent(
                "\(report.id.uuidString.lowercased()).json"
            )
        )

        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try contents(of: directory), [])
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    /// A write that stopped before the report file was written leaves
    /// the same kind of file behind, as does a delete with a leftover
    /// state file. Nothing lists or sends them, and the sweep removes
    /// both.
    func testOrphanScreenshotAndStateAreSweptOnFlush() async throws {
        let directory = try makeDirectory()
        try FileManager.default.createDirectory(
            at: directory, withIntermediateDirectories: true
        )
        let id = UUID().uuidString.lowercased()
        for name in ["\(id).jpg", "\(id).outbox.json"] {
            try Data([0xFF, 0xD8, 0xFF, 0xD9])
                .write(to: directory.appendingPathComponent(name))
        }
        let outbox = ReportOutbox(directory: directory)

        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try contents(of: directory), [])
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    /// A delivered entry loses its state first, then its report file,
    /// then its screenshot, so the report file is the commit point of
    /// the three removals.
    func testDeliveredEntryRemovesStateThenReportThenScreenshot() async throws {
        let directory = try makeDirectory()
        let remover = FailingFileRemover(failing: [])
        let outbox = ReportOutbox(directory: directory, remover: remover)
        let report = try makeReport(screenshot: true)
        let stem = report.id.uuidString.lowercased()
        ReportEngine.statuses = [201]

        let result = try await outbox.send(
            report, client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .delivered)
        XCTAssertEqual(
            remover.removed,
            ["\(stem).outbox.json", "\(stem).json", "\(stem).jpg"]
        )
        XCTAssertEqual(try contents(of: directory), [])
    }

    /// A delete that fails at any one of its steps stays where it
    /// stopped. Before the report file is gone the entry is whole and
    /// the next pass replays the same body; after it, the sweep removes
    /// what is left without sending anything.
    func testDeleteStopsAtTheFirstFileItCannotRemove() async throws {
        for step in FailingFileRemover.Step.allCases {
            let directory = try makeDirectory()
            let remover = FailingFileRemover(failing: [step])
            let outbox = ReportOutbox(directory: directory, remover: remover)
            let report = try makeReport(screenshot: true)
            let stem = report.id.uuidString.lowercased()
            let client = makeClient()
            ReportEngine.statuses = [201, 200]
            ReportEngine.requests = []

            _ = try await outbox.send(
                report, client: client, versionsMatch: true, now: now
            )
            XCTAssertEqual(
                try contents(of: directory), step.filesLeftOnDisk(stem: stem),
                "\(step)"
            )

            remover.failing = []
            let counts = await outbox.flush(
                client: client, versionsMatch: true, now: now
            )

            XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0), "\(step)")
            XCTAssertEqual(try contents(of: directory), [], "\(step)")
            XCTAssertEqual(
                ReportEngine.requests.count, step.requestsInSecondPass, "\(step)"
            )
            // The engine keys a report on its id and a canonical hash
            // of its body, not on the bytes of one request, so a resend
            // that carries the same report is answered 200.
            let resent = try ReportEngine.requests.map {
                try JSONDecoder().decode(ProblemReport.self, from: $0.body)
            }
            XCTAssertEqual(resent, Array(repeating: resent[0], count: resent.count), "\(step)")
            XCTAssertNotNil(resent[0].screenshotJPEG, "\(step)")
        }
    }

    /// The same stop against the real file system: the report file
    /// cannot be removed, so the screenshot and the state file stay
    /// with it and the entry is whole for the next pass. This is the
    /// state main left as a report file alone.
    func testDeleteKeepsTheScreenshotAndStateWhenTheReportFileStays() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        let stem = report.id.uuidString.lowercased()
        let reportFile = directory.appendingPathComponent("\(stem).json")
        _ = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )
        addTeardownBlock {
            try? FileManager.default.setAttributes(
                [.immutable: false], ofItemAtPath: reportFile.path
            )
        }
        try FileManager.default.setAttributes(
            [.immutable: true], ofItemAtPath: reportFile.path
        )
        ReportEngine.statuses = [201]

        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(try contents(of: directory), ["\(stem).jpg", "\(stem).json"])
    }

    /// Only a screenshot or a state file belongs to an entry without
    /// being the entry, and only when its name is a report id.
    func testLeftoverOwnerReadsOnlyScreenshotAndStateFiles() {
        let id = UUID()
        let stem = id.uuidString.lowercased()
        func file(_ name: String) -> URL {
            URL(fileURLWithPath: "/outbox", isDirectory: true)
                .appendingPathComponent(name)
        }

        XCTAssertEqual(ReportOutbox.leftoverOwner(of: file("\(stem).jpg")), id)
        XCTAssertEqual(ReportOutbox.leftoverOwner(of: file("\(stem).outbox.json")), id)
        XCTAssertNil(ReportOutbox.leftoverOwner(of: file("\(stem).json")))
        XCTAssertNil(ReportOutbox.leftoverOwner(of: file("\(stem).png")))
        XCTAssertNil(ReportOutbox.leftoverOwner(of: file("notes.jpg")))
        XCTAssertNil(ReportOutbox.leftoverOwner(of: file("\(stem).jpg.outbox.json")))
    }
}

/// A file remover that refuses one kind of outbox file, standing in
/// for a delete step that does not go through. Steps are named by the
/// role of the file in an entry, so a test says which removal fails.
private final class FailingFileRemover: OutboxFileRemover, @unchecked Sendable {
    enum Step: CaseIterable {
        case state
        case report
        case screenshot

        /// The files one entry keeps after this step failed, in the
        /// order the directory lists them.
        func filesLeftOnDisk(stem: String) -> [String] {
            switch self {
            case .state:
                return ["\(stem).jpg", "\(stem).json", "\(stem).outbox.json"]
            case .report:
                return ["\(stem).jpg", "\(stem).json"]
            case .screenshot:
                return ["\(stem).jpg"]
            }
        }

        /// The PUTs the next pass makes: the entry is resent while its
        /// report file is there, and the sweep sends nothing.
        var requestsInSecondPass: Int {
            self == .screenshot ? 1 : 2
        }

        init(file: URL) {
            if file.lastPathComponent.hasSuffix(".outbox.json") {
                self = .state
            } else if file.pathExtension == "jpg" {
                self = .screenshot
            } else {
                self = .report
            }
        }
    }

    nonisolated(unsafe) var failing: Set<Step>
    nonisolated(unsafe) private(set) var removed: [String] = []

    init(failing: Set<Step>) {
        self.failing = failing
    }

    func remove(_ url: URL) throws {
        if failing.contains(Step(file: url)) {
            throw CocoaError(.fileWriteNoPermission)
        }
        do {
            try FileManager.default.removeItem(at: url)
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            // A file that is already gone is not a failure: the delete
            // may reach a file it removed on an earlier attempt.
            return
        }
        removed.append(url.lastPathComponent)
    }
}
