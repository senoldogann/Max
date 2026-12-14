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

    static func measure(
        fixture: ReplyTimingFixture, sample: ReplyTimingFixture.Sample, app: XCUIApplication,
        transcript: XCUIElement, anchor: (key: String, top: CGFloat)?, send: XCUIElement,
        engine: ReplyTimingEngine, metrics: inout ReplyTimingMetrics
    ) async throws {
        var obs = Observations()
        E2EHarness.activate(send)
        metrics.sendCommandReturnedMS = obs.elapsed()
        while obs.elapsed() < 30_000 {
            let time = obs.elapsed()
            metrics.maxSampleGapMS = max(metrics.maxSampleGapMS, time - obs.lastSampleMS)
            obs.lastSampleMS = time
            snapshot(
                fixture: fixture, app: app, viewport: transcript.frame, anchor: anchor,
                obs: &obs, metrics: &metrics
            )
            if fixture.scenario == "approval" {
                approveIfNeeded(
                    sample: sample, app: app, viewport: transcript.frame, obs: &obs, metrics: &metrics
                )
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
                key: fixture.replyKey, app: app, transcript: transcript, obs: obs, metrics: &metrics
            )
        }
        metrics.finishReason = "observed"
    }

    private static func snapshot(
        fixture: ReplyTimingFixture, app: XCUIApplication, viewport: CGRect,
        anchor: (key: String, top: CGFloat)?, obs: inout Observations, metrics: inout ReplyTimingMetrics
    ) {
        let allParts = partQuery(app).allElementsBoundByIndex
        if let anchor, obs.observingAnchor {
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
            let status = app.descendants(matching: .any).matching(labelContains(fixtureHost))
                .allElementsBoundByIndex
                .filter { isVisible($0.frame, in: viewport) }
            if !status.isEmpty, metrics.firstStatusInViewportMS == nil {
                metrics.firstStatusInViewportMS = obs.elapsed()
            }
            metrics.statusInsertionsObserved += max(0, status.count - obs.lastStatusCount)
            obs.lastStatusCount = status.count
        }
    }

    private static func replyParts(_ elements: [XCUIElement], key: String) -> [XCUIElement] {
        // The first part speaks the whole fixture reply; the following parts
        // share its identifier and have no label. Include at most three.
        guard let start = elements.firstIndex(where: { $0.label.contains(key) }) else { return [] }
        let following = elements.dropFirst(start + 1).prefix(2).prefix(while: { $0.label.isEmpty })
        return [elements[start]] + Array(following)
    }

    private static func approveIfNeeded(
        sample: ReplyTimingFixture.Sample, app: XCUIApplication, viewport: CGRect,
        obs: inout Observations, metrics: inout ReplyTimingMetrics
    ) {
        guard metrics.approvalClickMS == nil else { return }
        let approval = E2EHarness.element(E2EHarness.ID.approvalCardTitle, in: app)
        if approval.exists {
            if !obs.sawApprovalAX {
                metrics.approvalInsertionsObserved += 1
                metrics.approvalFirstAXMS = obs.elapsed()
                obs.sawApprovalAX = true
            }
            if isVisible(approval.frame, in: viewport), metrics.approvalFirstInViewportMS == nil {
                metrics.approvalFirstInViewportMS = obs.elapsed()
            }
        }
        if sample.mode == "above", metrics.deliberateJumpMS == nil, obs.elapsed() >= 2_500 {
            deliberateJump(in: app, obs: &obs, metrics: &metrics)
        }
        let allow = app.buttons[E2EHarness.ID.approvalCardAllow].firstMatch
        guard allow.exists, isVisible(allow.frame, in: viewport) else { return }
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
        key: String, app: XCUIApplication, transcript: XCUIElement,
        obs: Observations, metrics: inout ReplyTimingMetrics
    ) async throws {
        var probe = obs
        deliberateJump(in: app, obs: &probe, metrics: &metrics)
        let until = probe.elapsed() + 10_000
        while probe.elapsed() < until {
            let parts = replyParts(partQuery(app).allElementsBoundByIndex, key: key)
            if let last = parts.last, isVisible(last.frame, in: transcript.frame) {
                metrics.finalPartCountAfterJump = parts.count
                metrics.finalPartSeenAfterJumpMS = probe.elapsed()
                return
            }
            try await Task.sleep(for: .milliseconds(100))
        }
        throw Failure.noObservableReplyAfterJump
    }
}
