import XCTest
@testable import MaxKitCore

/// The widget snapshot the apps write and the widget extensions read
/// (task 456). It carries fixed state words and counts only: no task
/// text can reach a Home Screen, Lock Screen or Control Center surface
/// because the model has no field for it (owner decision, 2026-12-16).
final class WidgetSnapshotTests: XCTestCase {
    private let written = Date(timeIntervalSince1970: 1_700_000_000)

    private func snapshot(
        working: Int = 0,
        needsYou: Int = 0,
        engineRunning: Bool = true
    ) -> WidgetSnapshot {
        WidgetSnapshot(
            workingCount: working,
            needsYouCount: needsYou,
            engineRunning: engineRunning,
            updatedAt: written
        )
    }

    func testNeedsYouWinsOverWorking() {
        let state = snapshot(working: 3, needsYou: 2).state(at: written)

        XCTAssertEqual(state, .needsYou)
    }

    func testWorkingAndIdle() {
        XCTAssertEqual(snapshot(working: 1).state(at: written), .working)
        XCTAssertEqual(snapshot().state(at: written), .idle)
    }

    func testStoppedEngineIsNotRunningEvenWithCounts() {
        let state = snapshot(working: 1, needsYou: 1, engineRunning: false)
            .state(at: written)

        XCTAssertEqual(state, .notRunning)
    }

    /// A snapshot nobody refreshed stops claiming a live state: after the
    /// stale window it reads stale, whatever it said when written.
    func testOldSnapshotIsStale() {
        let later = written.addingTimeInterval(WidgetSnapshot.staleAfter + 1)

        XCTAssertEqual(snapshot(working: 1).state(at: later), .stale)
        XCTAssertEqual(
            snapshot(engineRunning: false).state(at: later),
            .stale
        )
    }

    /// The writer's dedupe (task 456 slice 2b): a change writes at
    /// once, an unchanged snapshot only half-way to stale, so the
    /// Mac poller's cadence does not reload the timeline every poll
    /// and a live app never reads as out of date.
    func testReplacesOnlyOnChangeOrHalfWayToStale() {
        let first = snapshot(working: 1)
        XCTAssertTrue(first.replaces(nil))
        XCTAssertFalse(snapshot(working: 1).replaces(first))
        XCTAssertTrue(snapshot(working: 2).replaces(first))
        XCTAssertTrue(snapshot(working: 1, needsYou: 1).replaces(first))
        XCTAssertTrue(
            snapshot(working: 1, engineRunning: false).replaces(first))

        let halfStale = WidgetSnapshot(
            workingCount: 1, needsYouCount: 0, engineRunning: true,
            updatedAt: written.addingTimeInterval(
                WidgetSnapshot.staleAfter / 2))
        XCTAssertTrue(halfStale.replaces(first))
    }

    func testCountsNeverGoBelowZero() {
        let clamped = snapshot(working: -2, needsYou: -1)

        XCTAssertEqual(clamped.workingCount, 0)
        XCTAssertEqual(clamped.needsYouCount, 0)
        XCTAssertEqual(clamped.state(at: written), .idle)
    }

    /// The timeline asks for one reload when the snapshot turns stale and
    /// never polls: before that date it is the refresh date, after it
    /// there is none until the app writes a new snapshot.
    func testRefreshDateIsWhenTheSnapshotTurnsStale() {
        let snapshot = snapshot(working: 1)
        let staleAt = written.addingTimeInterval(WidgetSnapshot.staleAfter)

        XCTAssertEqual(snapshot.refreshDate(after: written), staleAt)
        XCTAssertNil(snapshot.refreshDate(after: staleAt))
        // At the refresh date itself the state already reads stale, so
        // the one reload never lands on a still-live claim.
        XCTAssertEqual(snapshot.state(at: staleAt), .stale)
    }

    func testStoreRoundTripsAndClears() throws {
        let suite = "WidgetSnapshotTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        let store = WidgetSnapshotStore(defaults: defaults)
        let snapshot = snapshot(working: 2, needsYou: 1)

        XCTAssertNil(try store.load())
        try store.save(snapshot)
        XCTAssertEqual(try store.load(), snapshot)
        store.clear()
        XCTAssertNil(try store.load())
    }

    /// A damaged payload is an error, never read as "no snapshot"
    /// (lead review of patch 1806: errors are not swallowed).
    func testDamagedPayloadThrows() throws {
        let suite = "WidgetSnapshotTests.\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        defaults.set(Data("not json".utf8), forKey: "widget.snapshot.v1")
        XCTAssertThrowsError(try WidgetSnapshotStore(defaults: defaults).load())
    }

    /// Direction B puts widget text on a scrim (task 456): white text
    /// on a bright wallpaper needs a dark scrim to reach 4.5:1, dark
    /// text on a dark wallpaper the light one, and text that already
    /// reaches the target needs none. The opacities are pinned, not
    /// just bounded, so an always-opaque scrim cannot pass.
    func testScrimOpacityReachesTheContrastTarget() {
        let white = MaxContrast.luminance(red: 1, green: 1, blue: 1)
        let black = MaxContrast.luminance(red: 0, green: 0, blue: 0)

        XCTAssertEqual(white, 1, accuracy: 0.001)
        XCTAssertEqual(black, 0, accuracy: 0.001)
        // The WCAG coefficients, one primary at a time.
        XCTAssertEqual(
            MaxContrast.luminance(red: 1, green: 0, blue: 0),
            0.2126,
            accuracy: 0.001
        )
        XCTAssertEqual(
            MaxContrast.luminance(red: 0, green: 1, blue: 0),
            0.7152,
            accuracy: 0.001
        )
        XCTAssertEqual(
            MaxContrast.luminance(red: 0, green: 0, blue: 1),
            0.0722,
            accuracy: 0.001
        )

        XCTAssertEqual(
            WidgetScrim.opacity(textLuminance: white, backgroundLuminance: white),
            0.535,
            accuracy: 0.001
        )
        XCTAssertEqual(
            WidgetScrim.opacity(textLuminance: black, backgroundLuminance: black),
            0.455,
            accuracy: 0.001
        )
        XCTAssertEqual(
            WidgetScrim.opacity(textLuminance: white, backgroundLuminance: black),
            0
        )
        // Mid-luminance text on a brighter background: only the dark
        // scrim can reach 4.5:1, so it wins over the light one.
        let mid = 0.19
        let opacity = WidgetScrim.opacity(
            textLuminance: mid,
            backgroundLuminance: 0.2
        )
        XCTAssertLessThan(opacity, 1)
        XCTAssertGreaterThanOrEqual(
            MaxContrast.ratio(
                textLuminance: mid,
                backgroundLuminance: MaxContrast.luminance(
                    red: 1 - opacity,
                    green: 1 - opacity,
                    blue: 1 - opacity
                )
            ),
            4.5
        )
    }
}
