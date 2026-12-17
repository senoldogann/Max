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
        for clip in AvatarCompanionClip.allCases {
            XCTAssertTrue(FileManager.default.fileExists(atPath: clip.url.path))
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
            ("mcp__max__memory_write", .memorySaving),
            ("memory_append", .memorySaving),
            ("mcp__max__memory_append", .memorySaving),
            ("memory_edit", .memorySaving),
            ("mcp__max__memory_edit", .memorySaving),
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

    /// The names the avatar maps for a memory write are the names the engine
    /// registers, read from `engine/src/maxd/agent/tools/memory.py`. A renamed
    /// tool fails this test instead of silently losing its clip (task 282).
    func testTheMemoryToolNamesAreTheEngines() throws {
        let names = try Self.engineToolNames(in: "engine/src/maxd/agent/tools/memory.py")
        let registered = Set(names)
        XCTAssertEqual(registered, avatarMemoryWriteTools)
        for tool in registered {
            XCTAssertEqual(avatarState(forTool: tool), .memorySaving, tool)
        }
    }

    /// The engine registers no goal tool that sets a goal's status, so no
    /// tool call can mark a goal done today. This pins the reason the
    /// `goal_achieved` reaction is driven by the goals list: if a status tool
    /// lands, this list changes and the mapping has to be reconsidered.
    func testNoGoalToolMarksAGoalDone() throws {
        let registered = try Self.engineToolNames(in: "engine/src/maxd/agent/tools/goals.py")
        XCTAssertEqual(registered, ["goal_list", "goal_create", "goal_update_progress"])
    }

    /// One reaction when a goal the app already held moved to done; nothing
    /// for a goal that arrives done (a new goal, or the first list after a
    /// launch), and nothing twice for the same goal.
    func testAGoalMarkedDoneEarnsOneReaction() {
        let tracked = goal(id: "g1", status: .tracking)
        let active = goal(id: "g2", status: .active)
        let done = goal(id: "g1", status: .done)

        XCTAssertEqual(goalAchievedReactions(from: [tracked, active], to: [done, active]), [.goalAchieved])
        // The first list after a launch shows a done goal; it was not marked here.
        XCTAssertEqual(goalAchievedReactions(from: [], to: [done]), [])
        // A goal created done is not a goal marked done.
        XCTAssertEqual(goalAchievedReactions(from: [active], to: [active, goal(id: "g3", status: .done)]), [])
        // The same list again plays nothing.
        XCTAssertEqual(goalAchievedReactions(from: [done], to: [done]), [])
        // A goal marked done and then reopened plays nothing.
        XCTAssertEqual(goalAchievedReactions(from: [done], to: [tracked]), [])
        // A reaction the resolver sees wins over the run's own states.
        var snapshot = Self.idle
        snapshot.hasInteractiveRun = true
        snapshot.pendingReactions = [.goalAchieved]
        XCTAssertEqual(resolveAvatarState(snapshot), .goalAchieved)
        // Blocked still preempts it.
        snapshot.pendingReactions.insert(.blocked)
        XCTAssertEqual(resolveAvatarState(snapshot), .blocked)
    }

    private func goal(id: String, status: GoalStatus) -> Goal {
        Goal(
            id: id, title: "Ship it", category: "Work", status: status,
            progressNote: "", createdAt: "2026-12-13T00:00:00+00:00"
        )
    }

    /// The tool names one engine file's registry registers, in order.
    private static func engineToolNames(in path: String) throws -> [String] {
        let url = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .appendingPathComponent("../../../../\(path)")
            .standardizedFileURL
        let source = try String(contentsOf: url, encoding: .utf8)
        let pattern = try NSRegularExpression(pattern: "_spec\\(\\s*\"([a-z_]+)\"")
        let range = NSRange(source.startIndex..<source.endIndex, in: source)
        return pattern.matches(in: source, range: range).compactMap { match in
            Range(match.range(at: 1), in: source).map { String(source[$0]) }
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

    /// Task 793: the clip plays only while it can be seen and the device is
    /// not saving power; each stop on its own shows the still instead.
    func testPlaybackStopsForEveryReasonOnItsOwn() {
        let playing = AvatarPlaybackConditions(
            sceneIsActive: true,
            reduceMotion: false,
            lowPowerMode: false,
            windowIsVisible: true,
            idleHasSettled: false
        )
        XCTAssertTrue(avatarPlaysVideo(playing))

        var stopped = playing
        stopped.sceneIsActive = false
        XCTAssertFalse(avatarPlaysVideo(stopped), "background scene")

        stopped = playing
        stopped.reduceMotion = true
        XCTAssertFalse(avatarPlaysVideo(stopped), "Reduce Motion")

        stopped = playing
        stopped.lowPowerMode = true
        XCTAssertFalse(avatarPlaysVideo(stopped), "Low Power Mode")

        stopped = playing
        stopped.windowIsVisible = false
        XCTAssertFalse(avatarPlaysVideo(stopped), "occluded or minimized Mac window")

        stopped = playing
        stopped.idleHasSettled = true
        XCTAssertFalse(avatarPlaysVideo(stopped), "idle settled to the still")
    }

    /// The idle clip settles after two of its 8-second loops.
    func testIdleSettlesAfterTwoLoops() {
        XCTAssertEqual(avatarIdleSettleSeconds, 16)
    }
}
