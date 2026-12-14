import Foundation
import XCTest
@testable import MaxKit

/// The outbox round trip against a stub engine: the files land first,
/// a 201 deletes the entry, and a 404, a 507 and a 401 each keep it
/// in their state until a later flush delivers it.
final class ReportOutboxTests: ReportOutboxTestCase {

    /// The Mac's Application Support is the user's shared folder: the
    /// outbox stays inside Max's own, apart from maxd's `reports`.
    func testMacOutboxLivesInMaxsOwnFolder() {
        let support = URL(fileURLWithPath: "/Users/owner/Library/Application Support", isDirectory: true)
        XCTAssertEqual(
            ReportOutbox.directory(inApplicationSupport: support).path,
            "/Users/owner/Library/Application Support/Max/ReportOutbox"
        )
    }

    func testSendDeliversAndDeletesTheEntry() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        ReportEngine.statuses = [201]

        let result = try await outbox.send(
            report, client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .delivered)
        let counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
        XCTAssertEqual(ReportEngine.requests.count, 1)
        let request = try XCTUnwrap(ReportEngine.requests.first)
        XCTAssertEqual(request.method, "PUT")
        XCTAssertEqual(
            request.path, "/v1/reports/\(report.id.uuidString.lowercased())"
        )
        let sent = try JSONDecoder().decode(ProblemReport.self, from: request.body)
        XCTAssertEqual(sent, report)
    }

    func testKeptStatesRetryUntilDelivered() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)
        let client = makeClient()

        ReportEngine.statuses = [404]
        var result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.needsMacUpdate))
        var counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertTrue(
            FileManager.default.fileExists(
                atPath: directory
                    .appendingPathComponent("\(report.id.uuidString.lowercased()).jpg")
                    .path
            )
        )

        ReportEngine.statuses = [507]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        var entries = await outbox.entries()
        XCTAssertEqual(entries.map(\.state), [.storeFull])

        ReportEngine.statuses = [401]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        entries = await outbox.entries()
        XCTAssertEqual(entries.map(\.state), [.waitingForRepair])

        ReportEngine.statuses = [200]
        counts = await outbox.flush(client: client, versionsMatch: true, now: now)
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 4)
        result = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.waiting))
    }

    /// A 426 (API version mismatch) keeps the entry like a 404,
    /// shown as an update to make, and the next flush once the
    /// versions match delivers it: never failed forever.
    func testVersionMismatchKeepsEntryUntilVersionsMatch() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        let client = makeClient()
        ReportEngine.statuses = [426]

        let result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.needsMacUpdate))
        var counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))

        // While the versions still differ the flush holds.
        counts = await outbox.flush(
            client: client, versionsMatch: false, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 1)

        ReportEngine.statuses = [201]
        counts = await outbox.flush(
            client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 2)
    }

    func testFailedEntryIsKeptVisibleAndNotResent() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        ReportEngine.statuses = [422]

        let result = try await outbox.send(
            report, client: makeClient(), versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .queued(.failed(status: 422)))
        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 1))
        XCTAssertEqual(ReportEngine.requests.count, 1)
    }

    func testSendWithoutClientQueuesFilesFirst() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: true)

        let result = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
        let stem = report.id.uuidString.lowercased()
        for name in ["\(stem).json", "\(stem).jpg", "\(stem).outbox.json"] {
            XCTAssertTrue(
                FileManager.default.fileExists(
                    atPath: directory.appendingPathComponent(name).path
                ),
                name
            )
        }
        let stored = try JSONDecoder().decode(
            ProblemReport.self,
            from: Data(
                contentsOf: directory.appendingPathComponent("\(stem).json")
            )
        )
        XCTAssertNil(stored.screenshotJPEG)
    }

    func testFlushHoldsWhileVersionsDiffer() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        _ = try await outbox.send(
            report, client: nil, versionsMatch: true, now: now
        )

        let counts = await outbox.flush(
            client: makeClient(), versionsMatch: false, now: now
        )

        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    func testServerErrorBacksOffBeforeRetrying() async throws {
        let outbox = ReportOutbox(directory: try makeDirectory())
        let report = try makeReport(screenshot: false)
        let client = makeClient()
        ReportEngine.statuses = [503]

        let result = try await outbox.send(
            report, client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(result, .queued(.waiting))

        ReportEngine.statuses = [201]
        var counts = await outbox.flush(
            client: client, versionsMatch: true, now: now
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 1, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 1)

        counts = await outbox.flush(
            client: client, versionsMatch: true,
            now: now.addingTimeInterval(31)
        )
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(ReportEngine.requests.count, 2)
    }

    /// The sheet opened while Max was unreachable, the connection came
    /// back while the owner typed, and only then was Send tapped: the
    /// report leaves with the client usable at Send, not the missing
    /// one of the moment the sheet opened.
    @MainActor
    func testReportOpenedOfflineIsDeliveredWhenSentAfterTheConnectionReturns() async throws {
        let directory = try makeDirectory()
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: directory))
        let report = try makeReport(screenshot: false)
        ReportEngine.statuses = [201]

        delivery.connectionLost()
        delivery.connectionUsable(client: makeClient())
        let result = try await delivery.send(report, now: now)

        XCTAssertEqual(result, .delivered)
        XCTAssertEqual(ReportEngine.requests.count, 1)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
    }

    /// Once the connection is lost, a send queues instead of trying the
    /// client of the connection that is gone.
    @MainActor
    func testSendAfterTheConnectionIsLostQueues() async throws {
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: try makeDirectory()))
        delivery.connectionUsable(client: makeClient())
        delivery.connectionLost()

        let result = try await delivery.send(try makeReport(screenshot: false), now: now)

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    /// A report written and sent while Max was unreachable waits in the
    /// outbox and leaves with the flush that follows a usable
    /// connection.
    @MainActor
    func testQueuedReportLeavesWithTheFlushAfterTheConnectionReturns() async throws {
        let directory = try makeDirectory()
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: directory))
        let queued = try await delivery.send(try makeReport(screenshot: false), now: now)
        XCTAssertEqual(queued, .queued(.waiting))
        ReportEngine.statuses = [201]

        delivery.connectionUsable(client: makeClient())
        await delivery.flushQueued(now: now)

        XCTAssertEqual(ReportEngine.requests.count, 1)
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: directory.path), [])
    }

    /// The connection became usable and was lost again before the flush
    /// it asked for could start (the iPhone starts that flush in a task
    /// of its own): the flush sends nothing, and a later send queues,
    /// so no report goes to the host the owner just left.
    @MainActor
    func testFlushThatStartsAfterTheConnectionIsLostSendsNothing() async throws {
        let delivery = ReportDelivery(outbox: ReportOutbox(directory: try makeDirectory()))
        _ = try await delivery.send(try makeReport(screenshot: false), now: now)

        delivery.connectionUsable(client: makeClient())
        delivery.connectionLost()
        await delivery.flushQueued(now: now)
        let result = try await delivery.send(try makeReport(screenshot: false), now: now)

        XCTAssertEqual(result, .queued(.waiting))
        XCTAssertEqual(ReportEngine.requests.count, 0)
    }

    /// The review of task 418 (finding 2, task 488): the root runs the
    /// flush inside SwiftUI's `.task(id:)`, and a connection change
    /// cancels that task while a request is in flight. The pass belongs
    /// to the outbox, so the cancelled caller does not take the request
    /// with it and the queued report still leaves.
    func testCancelledFlushStillDeliversTheQueuedReport() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let report = try makeReport(screenshot: false)
        let (client, requests, host) = HeldEngine.makeEngine()
        addTeardownBlock { HeldEngine.release(host: host) }
        _ = try await outbox.send(report, client: nil, versionsMatch: true, now: now)

        let flushing = Task { [now] in
            await outbox.flush(client: client, versionsMatch: true, now: now)
        }
        let arrived = await requests.next(
            "PUT /v1/reports/\(report.id.uuidString.lowercased())"
        )
        let put = try XCTUnwrap(arrived)
        flushing.cancel()
        put.answer(status: 201, body: "{}")
        _ = await flushing.value

        let counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try contents(of: directory), [])
    }

    /// The review of task 418 (finding 3, task 488): Send queues the
    /// report while a flush is in flight. The flush carries it in a
    /// further pass, and Send waits for that pass before it reads the
    /// entry back, so a report the engine holds is not reported as
    /// queued.
    func testSendDuringARunningFlushReturnsDelivered() async throws {
        let directory = try makeDirectory()
        let outbox = ReportOutbox(directory: directory)
        let first = try makeReport(screenshot: false)
        let second = try makeReport(screenshot: false)
        let (client, requests, host) = HeldEngine.makeEngine()
        addTeardownBlock { HeldEngine.release(host: host) }
        _ = try await outbox.send(first, client: nil, versionsMatch: true, now: now)

        let flushing = Task { [now] in
            await outbox.flush(client: client, versionsMatch: true, now: now)
        }
        let arrived = await requests.next(
            "PUT /v1/reports/\(first.id.uuidString.lowercased())"
        )
        let firstPut = try XCTUnwrap(arrived)
        let sending = Task { [now] in
            try await outbox.send(second, client: client, versionsMatch: true, now: now)
        }
        await until("the send waits in the running flush") {
            await outbox.hasCoalescedPass
        }

        firstPut.answer(status: 201, body: "{}")
        let secondArrived = await requests.next(
            "PUT /v1/reports/\(second.id.uuidString.lowercased())"
        )
        let secondPut = try XCTUnwrap(secondArrived)
        secondPut.answer(status: 201, body: "{}")

        let result = try await sending.value
        _ = await flushing.value
        XCTAssertEqual(result, .delivered)
        let counts = await outbox.counts()
        XCTAssertEqual(counts, ReportOutboxCounts(waiting: 0, failed: 0))
        XCTAssertEqual(try contents(of: directory), [])
    }
}
