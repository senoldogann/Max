import Foundation
import XCTest
@testable import MaxKit

/// A scripted live client: yields the scripted events, records ACKs.
/// The model under test drives it instead of a socket.
actor FakeLiveStreamClient: LiveStreamClient {
    private let events: [LiveStreamEvent]
    private(set) var acknowledged: [UInt64] = []

    init(events: [LiveStreamEvent]) {
        self.events = events
    }

    nonisolated func connect(
        baseURL: URL,
        token: String,
        stream: LiveStreamKind,
        maxWidth: Int,
        maxHeight: Int,
        reconnectPolicy: LiveReconnectPolicy
    ) -> AsyncThrowingStream<LiveStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                for event in await self.events {
                    continuation.yield(event)
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    func stop() async throws {}

    func requestKeyFrame() async throws {}

    func acknowledgeDesktopFrame(sequence: UInt64) async throws {
        acknowledged.append(sequence)
    }
}

/// A desktop reconnect after an engine restart ACKs the new
/// connection's sequences from scratch: the previous connection's ACK
/// state must not carry over, or ACKs for the new low sequences are
/// suppressed and the window stalls.
final class DesktopLiveViewModelTests: XCTestCase {

    func testReconnectAcksFromScratch() async throws {
        let key = try recordedKeyPayload()
        let delta = try recordedDeltaPayload()
        let events: [LiveStreamEvent] = [
            .frame(Self.desktopFrame(sequence: 100, type: .h264Key, payload: key)),
            .frame(Self.desktopFrame(sequence: 101, type: .h264Delta, payload: delta)),
            .frame(Self.desktopFrame(sequence: 102, type: .h264Delta, payload: delta)),
            .frame(Self.desktopFrame(sequence: 103, type: .h264Delta, payload: delta)),
            .frame(Self.desktopFrame(sequence: 104, type: .h264Delta, payload: delta)),
            .frame(Self.desktopFrame(sequence: 105, type: .h264Delta, payload: delta)),
            .reconnecting(attempt: 1),
            .frame(Self.desktopFrame(sequence: 1, type: .h264Key, payload: key)),
            .frame(Self.desktopFrame(sequence: 2, type: .h264Delta, payload: delta)),
            .frame(Self.desktopFrame(sequence: 3, type: .h264Delta, payload: delta)),
        ]
        let client = FakeLiveStreamClient(events: events)
        let model = await DesktopLiveViewModel(
            client: client,
            baseURL: URL(string: "http://127.0.0.1:8770")!,
            token: "test-token",
            maxWidth: 320,
            maxHeight: 200
        )
        await model.start()
        let expected: [UInt64] = [100, 101, 102, 103, 104, 105, 1, 2, 3]
        let deadline = Date().addingTimeInterval(5)
        // An actor's property cannot be read inside a non-async
        // autoclosure, so the list is read before it is asserted.
        while await client.acknowledged != expected, Date() < deadline {
            try await Task.sleep(for: .milliseconds(10))
        }
        let acknowledged = await client.acknowledged
        XCTAssertEqual(acknowledged, expected)
    }

    private static func desktopFrame(
        sequence: UInt64, type: LiveFrameType, payload: Data
    ) -> LiveFrame {
        LiveFrame(
            stream: .desktop, frameType: type, sequence: sequence,
            captureTimestampMs: 1_795_000_000_000, width: 320, height: 200,
            payload: payload
        )
    }

    private func recordedKeyPayload() throws -> Data {
        try recordedFrame(DesktopFrameFixtures.keyFrameHex).payload
    }

    private func recordedDeltaPayload() throws -> Data {
        try recordedFrame(DesktopFrameFixtures.deltaFrameHex).payload
    }

    private func recordedFrame(_ recorded: String) throws -> LiveFrame {
        let hex = recorded.filter { !$0.isWhitespace }
        var bytes = [UInt8]()
        bytes.reserveCapacity(hex.count / 2)
        var index = hex.startIndex
        while index < hex.endIndex {
            let next = hex.index(index, offsetBy: 2)
            bytes.append(try XCTUnwrap(UInt8(hex[index..<next], radix: 16)))
            index = next
        }
        return try decodeLiveFrame(Data(bytes))
    }
}
