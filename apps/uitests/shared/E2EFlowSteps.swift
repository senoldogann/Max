import XCTest

/// The steps the shared flows and the chat tests take against the app and
/// the e2e script (task 476 moved them out of `E2EHarness.swift`). Every
/// check throws through `check(_:_:)`, so a flow ends at its first failure.
@MainActor
extension E2EHarness {

    /// POSTs one signal to the script's listener: run-ui-tests.sh serves
    /// POST /signal/<name> on 127.0.0.1:8772 and writes the signal file
    /// the script waits for. The test runner is sandboxed and cannot
    /// write the file itself (CI on #133: NSCocoaErrorDomain 513), so the
    /// test signals over HTTP; the listener answers 2xx only for an
    /// expected name. The test process runs on the Mac host on both
    /// platforms, so the loopback address reaches the listener from the
    /// iOS runner too; only the app under test runs in the Simulator.
    static func postSignal(_ name: String) async throws {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8772/signal/\(name)")!)
        request.httpMethod = "POST"
        let (_, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        try check(
            (200..<300).contains(status), "signal listener answered \(status) for '\(name)'"
        )
    }

    /// Waits until the restarted e2e maxd answers its public health route.
    /// The script starts maxd only after the restart signal, and a cold
    /// `uv run` on a CI runner took 11 s (CI on #140), so the app's own
    /// recovery budget is measured from the moment maxd is up, not from
    /// the signal.
    static func awaitMaxdUp(timeout: TimeInterval) async throws {
        let health = engineURL.appendingPathComponent("v1/health")
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if let (_, response) = try? await URLSession.shared.data(from: health),
                (response as? HTTPURLResponse)?.statusCode == 200
            {
                return
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        try check(false, "the restarted maxd did not answer /v1/health within \(Int(timeout)) s")
    }

    /// Types `outgoingText` into the composer, sends it, and waits for the
    /// scripted reply to appear. Shared by the Mac and iOS chat tests.
    static func sendMessageAndAwaitReply(in app: XCUIApplication) throws {
        let composer = composer(in: app)
        try check(
            composer.waitForExistence(timeout: 20),
            "composer '\(ID.composer)' did not appear; is maxd running on the "
                + "MAX_DATA_DIR the runner passed?"
        )
        activate(composer)
        composer.typeText(outgoingText)

        let send = app.buttons[ID.send]
        try check(send.waitForExistence(timeout: 5), "send button '\(ID.send)' missing")
        // Task 803: idle, the send circle's value is "idle"; while a
        // reply runs it reads "queue" behind the queue glyph.
        try check(
            (send.value as? String) == "idle",
            "send value '\(String(describing: send.value))' is not idle"
        )
        activate(send)

        let reply = element(containingLabel: expectedReplyText, in: app)
        try check(
            reply.waitForExistence(timeout: 20),
            "scripted reply '\(expectedReplyText)' did not appear"
        )
    }
}
