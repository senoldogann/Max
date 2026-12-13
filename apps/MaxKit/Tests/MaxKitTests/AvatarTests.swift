import Foundation
import XCTest
@testable import MaxKit

final class AvatarTests: XCTestCase {

    private struct Manifest: Decodable {
        struct State: Decodable {
            let loop: Bool
            let accent_token: String
        }

        let states: [String: State]
    }

    private static let manifestURL = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent()
        .appendingPathComponent("../../../../assets/brand/manifest.json")
        .standardizedFileURL

    private static let idle = AvatarSnapshot(
        isConnected: true,
        isVoiceActive: false,
        isAwaitingApproval: false,
        pendingReactions: [],
        activeToolName: nil,
        streamedTextLength: 0,
        hasInteractiveRun: false,
        hasScheduledRun: false
    )

    /// The enum mirrors `assets/brand/manifest.json`: same states, loop flags and accents.
    func testStatesMirrorTheManifest() throws {
        let manifest = try JSONDecoder().decode(Manifest.self, from: Data(contentsOf: Self.manifestURL))

        XCTAssertEqual(Set(manifest.states.keys), Set(AvatarState.allCases.map(\.rawValue)))
        for state in AvatarState.allCases {
            let entry = try XCTUnwrap(manifest.states[state.rawValue])
            XCTAssertEqual(state.loops, entry.loop, "\(state) loop flag")
            XCTAssertEqual(state.accent.rawValue, entry.accent_token, "\(state) accent")
        }
    }

    func testEveryClipShipsInTheBundle() {
        for state in AvatarState.allCases {
            XCTAssertTrue(FileManager.default.fileExists(atPath: AvatarMedia.clipURL(for: state).path))
        }
    }

    func testTheStillShipsInTheBundle() {
        XCTAssertNotNil(Bundle.module.url(forResource: AvatarMedia.stillImageName, withExtension: "png"))
    }

    /// The resting elf lands centered in the avatar square at the share asked for, and the clip
    /// frame around it is larger than the square, so jumps draw past it.
    func testTheClipFrameCentersTheRestingElf() {
        let size: CGFloat = 80
        let frame = AvatarFraming.clipFrame(size: size, elfShare: AvatarFraming.bareElfShare)
        let scale = frame.side / AvatarFraming.clipSide
        let elf = AvatarFraming.restingElf
        let elfCenterX = size / 2 + frame.offset.width + (elf.midX - AvatarFraming.clipSide / 2) * scale
        let elfCenterY = size / 2 + frame.offset.height + (elf.midY - AvatarFraming.clipSide / 2) * scale

        XCTAssertEqual(elf.height * scale, size * AvatarFraming.bareElfShare, accuracy: 0.001)
        XCTAssertEqual(elfCenterX, size / 2, accuracy: 0.001)
        XCTAssertEqual(elfCenterY, size / 2, accuracy: 0.001)
        XCTAssertGreaterThan(frame.side, size)
    }

    func testPrecedenceFollowsTheMotionDoc() {
        var snapshot = Self.idle
        snapshot.hasInteractiveRun = true
        snapshot.activeToolName = "mcp__max__browser_act"
        XCTAssertEqual(resolveAvatarState(snapshot), .browserUse)

        snapshot.pendingReactions = [.completed, .memorySaving]
        XCTAssertEqual(resolveAvatarState(snapshot), .memorySaving)

        snapshot.pendingReactions.insert(.blocked)
        XCTAssertEqual(resolveAvatarState(snapshot), .blocked)

        snapshot.isAwaitingApproval = true
        XCTAssertEqual(resolveAvatarState(snapshot), .askRisky)

        snapshot.isVoiceActive = true
        XCTAssertEqual(resolveAvatarState(snapshot), .voiceLive)

        snapshot.isConnected = false
        XCTAssertEqual(resolveAvatarState(snapshot), .sleeping)
    }

    func testRunWithoutAToolThinksWritesOrRunsTheSchedule() {
        XCTAssertEqual(resolveAvatarState(Self.idle), .idle)

        var scheduled = Self.idle
        scheduled.hasScheduledRun = true
        XCTAssertEqual(resolveAvatarState(scheduled), .scheduleRun)

        var interactive = scheduled
        interactive.hasInteractiveRun = true
        XCTAssertEqual(resolveAvatarState(interactive), .thinking)

        interactive.streamedTextLength = 41
        XCTAssertEqual(resolveAvatarState(interactive), .writing)

        interactive.activeToolName = "unknown_tool"
        XCTAssertEqual(resolveAvatarState(interactive), .writing)
    }

    func testToolNamesMapToStates() {
        let expected: [(String, AvatarState?)] = [
            ("desktop_act", .desktopAct),
            ("mcp__max__desktop_look", .desktopAct),
            ("browser_navigate", .browserUse),
            ("browser_look", .searching),
            ("browser_find", .searching),
            ("browser_check", .browserUse),
            ("web_search", .searching),
            ("memory_write", .memorySaving),
            ("mcp__max__memory_append", .memorySaving),
            ("memory_edit", nil),
            ("soul_edit", nil),
            ("create_goal", .creating),
            ("write_file", .creating),
            ("draft_email", .writing),
            ("edit_file", .writing),
            ("unknown_tool", nil),
        ]
        for (tool, state) in expected {
            XCTAssertEqual(avatarState(forTool: tool), state, tool)
        }
    }

    func testDwellHoldsLowerPriorityStates() {
        let shown = Date(timeIntervalSince1970: 1_000)

        XCTAssertEqual(
            nextAvatarTransition(displayed: .thinking, shownSince: shown, target: .thinking, now: shown),
            .keep
        )
        XCTAssertEqual(
            nextAvatarTransition(displayed: .searching, shownSince: shown, target: .thinking, now: shown + 0.5),
            .holdUntil(shown + avatarMinimumDwell)
        )
        XCTAssertEqual(
            nextAvatarTransition(displayed: .searching, shownSince: shown, target: .thinking, now: shown + 1.2),
            .show(.thinking)
        )
        XCTAssertEqual(
            nextAvatarTransition(displayed: .searching, shownSince: shown, target: .askRisky, now: shown + 0.1),
            .show(.askRisky)
        )
        XCTAssertEqual(
            nextAvatarTransition(displayed: .browserUse, shownSince: shown, target: .completed, now: shown),
            .show(.completed)
        )
    }
}
