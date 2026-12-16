import Foundation
import XCTest

@MainActor
extension ReplyTimingFlow {
    private struct Observations {
        let origin = ProcessInfo.processInfo.systemUptime
        var lastSampleMS = 0
        var nextEnginePollMS = 0
        var lastStatusCount = 0
        var sawApprovalAX = false
        var observingAnchor = true

        func elapsed() -> Int {
            Int((ProcessInfo.processInfo.systemUptime - origin) * 1_000)
        }
    }

    @MainActor
    struct TranscriptSnapshot {
        struct Part {
            let label: String
            let frame: CGRect
        }

        private(set) var parts: [Part] = []
        private(set) var viewport: CGRect?
        private(set) var statusFrames: [CGRect] = []
        private(set) var approvalFrame: CGRect?

        init(app: XCUIApplication, composerCenterX: CGFloat) throws {
            // Task 600: indexed element handles outlive their query. The Mac
            // approval case lost index 8 while reading its label, before Allow.
            // Read attributes from one immutable tree, not a series of queries.
            var pending = [try app.snapshot()]
            while let element = pending.popLast() {
                let frame = element.frame
                if element.elementType == .scrollView, frame.width > 100,
                    frame.minX <= composerCenterX, frame.maxX >= composerCenterX,
                    frame.height > (viewport?.height ?? 0)
                {
                    viewport = frame
                }
                if element.identifier == ReplyTimingFlow.partID {
                    parts.append(Part(label: element.label, frame: frame))
                }
                if element.identifier == E2EHarness.ID.approvalCardTitle, approvalFrame == nil {
                    approvalFrame = frame
                }
                if element.label.contains(ReplyTimingFlow.fixtureHost) {
                    statusFrames.append(frame)
                }
                pending.append(contentsOf: element.children.reversed())
            }
        }
    }

    static func measure(
        fixture: ReplyTimingFixture, sample: ReplyTimingFixture.Sample, app: XCUIApplication,
        composerCenterX: CGFloat, anchor: (key: String, top: CGFloat)?, send: XCUIElement,
        engine: ReplyTimingEngine, metrics: inout ReplyTimingMetrics
    ) async throws {
        var obs = Observations()
        E2EHarness.activate(send)
        metrics.sendCommandReturnedMS = obs.elapsed()
        while obs.elapsed() < 30_000 {
            let time = obs.elapsed()
            metrics.maxSampleGapMS = max(metrics.maxSampleGapMS, time - obs.lastSampleMS)
            obs.lastSampleMS = time
            if let view = try? TranscriptSnapshot(app: app, composerCenterX: composerCenterX),
                let viewport = view.viewport
            {
                observe(
                    view, fixture: fixture, viewport: viewport, anchor: anchor, obs: &obs, metrics: &metrics
                )
                if fixture.scenario == "approval" {
                    approveIfNeeded(
                        sample: sample, app: app, approvalFrame: view.approvalFrame,
                        viewport: viewport, obs: &obs, metrics: &metrics
                    )
                }
            } else {
                metrics.unavailableSampleTicks += 1
            }
            if metrics.engineCompletionObservedMS == nil, time >= obs.nextEnginePollMS {
                if try await engine.completed(chatID: sample.chatID, replyKey: fixture.replyKey) {
                    metrics.engineCompletionObservedMS = obs.elapsed()
                }
                obs.nextEnginePollMS = obs.elapsed() + 250
            }
            // Leave all three possible sections time to materialize. This is
            // measurement tail, not product latency or a hard performance threshold.
            let tail = ["long", "browser"].contains(fixture.scenario) ? 5_200 : 900
            if let done = metrics.engineCompletionObservedMS, obs.elapsed() - done >= tail { break }
            try await Task.sleep(for: .milliseconds(80))
        }
        guard metrics.engineCompletionObservedMS != nil else { throw Failure.noCompletedReplyInFixture }
        if sample.mode == "above" || metrics.lastCompletedPartInViewportMS == nil {
            try await probeUnseenReply(
                key: fixture.replyKey, app: app, composerCenterX: composerCenterX, obs: obs, metrics: &metrics
            )
        }
        metrics.finishReason = "observed"
    }

    private static func observe(
        _ view: TranscriptSnapshot, fixture: ReplyTimingFixture, viewport: CGRect,
        anchor: (key: String, top: CGFloat)?, obs: inout Observations, metrics: inout ReplyTimingMetrics
    ) {
        let allParts = view.parts
        if allParts.isEmpty { metrics.emptyPartSampleTicks += 1 }
        if let anchor, obs.observingAnchor, !allParts.isEmpty {
            if let row = allParts.first(where: { $0.label.contains(anchor.key) }),
                isVisible(row.frame, in: viewport)
            {
                let shift = abs(Double(row.frame.minY - anchor.top))
                metrics.anchorMaxShiftPoints = max(metrics.anchorMaxShiftPoints ?? 0, shift)
            } else {
                metrics.anchorDisappeared = true
            }
        }
        let latest = replyParts(allParts, key: fixture.replyKey)
        if latest.count > metrics.replyPartCountObserved {
            let now = obs.elapsed()
            if metrics.firstCompletedPartAXMS == nil { metrics.firstCompletedPartAXMS = now }
            metrics.lastCompletedPartAXMS = now
            metrics.replyPartCountObserved = latest.count
            metrics.lastCompletedPartInViewportMS = nil
        }
        if let first = latest.first, isVisible(first.frame, in: viewport),
            metrics.firstCompletedPartInViewportMS == nil
        {
            metrics.firstCompletedPartInViewportMS = obs.elapsed()
        }
        if latest.count == metrics.replyPartCountObserved,
            let last = latest.last, isVisible(last.frame, in: viewport),
            metrics.lastCompletedPartInViewportMS == nil
        {
            metrics.lastCompletedPartInViewportMS = obs.elapsed()
        }
        if fixture.scenario == "browser" {
            // The product has no AX identifier for the browsing narration.
            // Match only the synthetic host, never its localized status words.
            let status = view.statusFrames.filter { isVisible($0, in: viewport) }
            if !status.isEmpty, metrics.firstStatusInViewportMS == nil {
                metrics.firstStatusInViewportMS = obs.elapsed()
            }
            metrics.statusInsertionsObserved += max(0, status.count - obs.lastStatusCount)
            obs.lastStatusCount = status.count
        }
    }

    private static func replyParts(
        _ elements: [TranscriptSnapshot.Part], key: String
    ) -> [TranscriptSnapshot.Part] {
        // The first part speaks the whole fixture reply; the following parts
        // share its identifier and have no label. Include at most three.
        guard let start = elements.firstIndex(where: { $0.label.contains(key) }) else { return [] }
        let following = elements.dropFirst(start + 1).prefix(2).prefix(while: { $0.label.isEmpty })
        return [elements[start]] + Array(following)
    }

    private static func approveIfNeeded(
        sample: ReplyTimingFixture.Sample, app: XCUIApplication, approvalFrame: CGRect?, viewport: CGRect,
        obs: inout Observations, metrics: inout ReplyTimingMetrics
    ) {
        guard metrics.approvalClickMS == nil else { return }
        if let approvalFrame {
            if !obs.sawApprovalAX {
                metrics.approvalInsertionsObserved += 1
                metrics.approvalFirstAXMS = obs.elapsed()
                obs.sawApprovalAX = true
            }
            if isVisible(approvalFrame, in: viewport), metrics.approvalFirstInViewportMS == nil {
                metrics.approvalFirstInViewportMS = obs.elapsed()
            }
        }
        if sample.mode == "above", metrics.deliberateJumpMS == nil, obs.elapsed() >= 2_500 {
            deliberateJump(in: app, obs: &obs, metrics: &metrics)
        }
        let allow = app.buttons[E2EHarness.ID.approvalCardAllow].firstMatch
        guard allow.exists, allow.isHittable, allow.isEnabled,
            isVisible(allow.frame, in: viewport)
        else { return }
        obs.observingAnchor = false
        metrics.approvalClickMS = obs.elapsed()
        E2EHarness.activate(allow)
    }

    private static func deliberateJump(
        in app: XCUIApplication, obs: inout Observations, metrics: inout ReplyTimingMetrics
    ) {
        let jump = E2EHarness.element(jumpID, in: app)
        guard jump.exists else { return }
        obs.observingAnchor = false
        metrics.deliberateJumpMS = obs.elapsed()
        E2EHarness.activate(jump)
    }

    private static func probeUnseenReply(
        key: String, app: XCUIApplication, composerCenterX: CGFloat,
        obs: Observations, metrics: inout ReplyTimingMetrics
    ) async throws {
        var probe = obs
        deliberateJump(in: app, obs: &probe, metrics: &metrics)
        let until = probe.elapsed() + 10_000
        while probe.elapsed() < until {
            if let view = try? TranscriptSnapshot(app: app, composerCenterX: composerCenterX),
                let viewport = view.viewport
            {
                let parts = replyParts(view.parts, key: key)
                if let last = parts.last, isVisible(last.frame, in: viewport) {
                    metrics.finalPartCountAfterJump = parts.count
                    metrics.finalPartSeenAfterJumpMS = probe.elapsed()
                    return
                }
            }
            try await Task.sleep(for: .milliseconds(100))
        }
        throw Failure.noObservableReplyAfterJump
    }
}
