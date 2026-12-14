import Foundation
import XCTest
@testable import MaxKit

/// One desktop stream serves every view of it: the card, and the full-screen
/// viewer over it. The first viewer connects, the last one disconnects, and
/// nothing in between opens a second socket or closes the first. Before this
/// rule the desktop model had no owners, so either view's disappearance
/// stopped the other's picture.
final class LiveDesktopOwnershipTests: XCTestCase {

    @MainActor
    func testTheCardAndTheViewerShareOneStream() async {
        let streams = FakeDesktopStreams()
        let model = makeModel(streams: streams)

        await model.start()
        XCTAssertEqual(model.viewerCount, 1, "the card connects")
        XCTAssertTrue(model.isStreaming)
        XCTAssertEqual(streams.connections, 1)

        await model.start()
        XCTAssertEqual(model.viewerCount, 2, "the viewer joins the card's stream")
        XCTAssertEqual(streams.connections, 1, "no second connection")

        await model.stop()
        XCTAssertEqual(model.viewerCount, 1, "the viewer leaves first")
        XCTAssertTrue(model.isStreaming, "the card keeps its stream")

        await model.stop()
        XCTAssertEqual(model.viewerCount, 0)
        XCTAssertFalse(model.isStreaming)
        XCTAssertEqual(streams.connections, 1, "one stream for the whole viewer session")
    }

    @MainActor
    func testAnExtraStopStopsNothing() async {
        let streams = FakeDesktopStreams()
        let model = makeModel(streams: streams)

        await model.stop()
        XCTAssertEqual(model.viewerCount, 0)
        XCTAssertFalse(model.isStreaming)
        XCTAssertEqual(streams.connections, 0)

        await model.start()
        await model.stop()
        await model.stop()
        XCTAssertEqual(model.viewerCount, 0)
        XCTAssertFalse(model.isStreaming)
    }

    /// The viewer opens no stream of its own: a retry with no viewer left
    /// does nothing, and the card's retry reuses its own connection.
    @MainActor
    func testRetryWaitsForAViewer() async {
        let streams = FakeDesktopStreams()
        let model = makeModel(streams: streams)

        await model.retry()
        XCTAssertEqual(streams.connections, 0, "nothing to retry without a viewer")

        await model.start()
        await model.retry()
        XCTAssertEqual(streams.connections, 1, "a running stream is not reopened")
    }

    /// A stop that is still telling maxd to stop must not wipe or close the
    /// stream a start opened meanwhile, and the cancelled task's exit must not
    /// make the new stream look closed: `isStreaming` would read false and the
    /// next viewer would open a second connection.
    @MainActor
    func testAStopRacingAStartLeavesTheNewStreamRunning() async {
        let streams = FakeDesktopStreams()
        let model = makeModel(streams: streams)

        await model.start()
        let stopping = Task { await model.stop() }
        await Task.yield()
        await model.start()
        await stopping.value
        for _ in 0..<10 { await Task.yield() }

        XCTAssertEqual(model.viewerCount, 1)
        XCTAssertTrue(model.isStreaming, "the old task's exit must not clear the new stream")
        XCTAssertEqual(streams.connections, 2, "one connection for each start")

        await model.start()
        XCTAssertEqual(streams.connections, 2, "a joining viewer shares the new stream")
    }

    /// The viewer that opens after the desktop stream ended on its own starts
    /// it again, as the browser model does, instead of showing the failure.
    @MainActor
    func testAViewerJoiningAnEndedStreamReopensIt() async {
        let streams = FakeDesktopStreams()
        let model = makeModel(streams: streams)

        await model.start()
        streams.failAll()
        for _ in 0..<10 { await Task.yield() }
        XCTAssertFalse(model.isStreaming, "the stream ended on its own")
        XCTAssertNotNil(model.errorMessage)

        await model.start()
        XCTAssertEqual(model.viewerCount, 2)
        XCTAssertTrue(model.isStreaming)
        XCTAssertEqual(streams.connections, 2, "the joining viewer reopened it")
        XCTAssertNil(model.errorMessage)
    }

    @MainActor
    private func makeModel(streams: FakeDesktopStreams) -> DesktopLiveViewModel {
        DesktopLiveViewModel(
            client: LiveClient(session: URLSession(configuration: .ephemeral)),
            maxWidth: 1280,
            maxHeight: 800,
            connector: { _, _, _ in streams.connect() }
        )
    }
}

/// A desktop stream the test drives: it counts the connections it was asked
/// for and holds each one open until the test ends, so the model's own state
/// is what the assertions see.
@MainActor
private final class FakeDesktopStreams {
    private(set) var connections = 0
    private var continuations: [AsyncThrowingStream<LiveStreamEvent, Error>.Continuation] = []

    func connect() -> AsyncThrowingStream<LiveStreamEvent, Error> {
        connections += 1
        return AsyncThrowingStream { continuation in
            self.continuations.append(continuation)
        }
    }

    /// Ends every open connection with an error, as a dropped socket does.
    func failAll() {
        for continuation in continuations {
            continuation.finish(throwing: URLError(.networkConnectionLost))
        }
    }
}
