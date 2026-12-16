import MaxKit
import SwiftUI

/// The welcome window's iPhone access step: the Mac's tailnet address and the
/// port Tailscale forwards to Max, edited and saved through the same
/// `EngineSettingsSession` Settings → Engine uses, then the engine's restart
/// waited out. Nothing is sent while the draft is invalid, so a reserved port
/// or an address that is not a `ts.net` name stops before the engine.
///
/// The two fields appear only once the engine answers, because the step reads
/// `GET /v1/settings`; a Mac with Tailscale off keeps the step with both
/// fields empty and the pairing sheet's setup text, and no step here falls
/// back to a public address or a tunnel.
struct MacOnboardingIPhoneAccess: View {
    @State private var session: EngineSettingsSession?
    @State private var connectFailed = false

    var body: some View {
        Section {
            if let session, session.snapshot != nil {
                fields(session)
            } else if let session, let loadError = session.loadError {
                loadFailure(loadError)
            } else if connectFailed {
                connectFailure
            } else {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    MaxTheme.text("Loading settings…", style: .caption)
                }
            }
        } header: {
            Text("iPhone access")
        } footer: {
            MaxTheme.text(
                "Your Mac’s Tailscale address, and the port Tailscale forwards to Max. Ports 443, 10000 and 8770 are not available.",
                style: .caption
            )
        }
        .task { await start() }
        .task(id: session?.phase) {
            guard let session, session.phase == .restarting else { return }
            await session.awaitRestart(attempts: 30, pause: .seconds(1))
        }
    }

    // MARK: - Rows

    @ViewBuilder
    private func fields(_ settings: EngineSettingsSession) -> some View {
        TextField(
            "Address", text: addressBinding(settings),
            prompt: Text(verbatim: "https://your-mac.tailnet-name.ts.net")
        )
        .accessibilityIdentifier("onboarding-iphone-address")
        TextField("Port", text: portBinding(settings))
            .accessibilityIdentifier("onboarding-iphone-port")
        ForEach(Array(settings.draft.problems.enumerated()), id: \.offset) { _, problem in
            MaxTheme.verbatim(draftProblemText(problem), style: .caption)
                .accessibilityIdentifier("onboarding-iphone-problem")
        }
        if settings.restartFinished {
            MaxTheme.text("Saved. Max restarted with the new settings.", style: .caption)
                .accessibilityIdentifier("onboarding-iphone-restarted")
        }
        if settings.restartUnconfirmed {
            MaxTheme.verbatim(
                String(
                    localized:
                        "Saved, but Max could not confirm the restart. The settings shown are the ones Max reports now."
                ),
                style: .caption
            )
            .accessibilityIdentifier("onboarding-iphone-restart-unconfirmed")
        }
        if let loadError = settings.loadError {
            MaxTheme.verbatim(loadError, style: .caption)
                .accessibilityIdentifier("onboarding-iphone-load-error")
        }
        if settings.restartFailed {
            MaxTheme.verbatim(
                String(localized: "Max did not start again. Open Max again, then try once more."),
                style: .caption
            )
            .accessibilityIdentifier("onboarding-iphone-restart-failed")
        }
        if let failure = settings.failure {
            MaxTheme.verbatim(failureWords(failure), style: .caption)
                .accessibilityIdentifier("onboarding-iphone-failure")
        }
        HStack(spacing: 12) {
            if settings.phase == .saving || settings.phase == .restarting {
                ProgressView().controlSize(.small)
                MaxTheme.text(
                    settings.phase == .saving ? "Saving…" : "Restarting Max…", style: .caption
                )
            }
            Spacer(minLength: 12)
            Button("Save and restart") {
                Task { await settings.save() }
            }
            .maxPointerCursor()
            .disabled(!settings.hasChanges || settings.phase != .ready)
            .accessibilityIdentifier("onboarding-iphone-save")
        }
    }

    /// The settings could not be read: say why and offer a retry, instead
    /// of editable fields holding defaults the engine never reported.
    private func loadFailure(_ text: String) -> some View {
        HStack(spacing: 10) {
            MaxIcon.alert.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 12)
            Button("Try again") {
                Task { await start() }
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityIdentifier("onboarding-iphone-load-retry")
        }
    }

    private var connectFailure: some View {
        HStack(spacing: 10) {
            MaxIcon.alert.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.text("Max isn’t running", style: .caption)
            Spacer(minLength: 12)
            Button("Try again") {
                Task { await start() }
            }
            .maxPointerCursor()
            .controlSize(.small)
            .accessibilityIdentifier("onboarding-iphone-retry")
        }
    }

    // MARK: - Reading and saving

    /// Builds the session once the engine's token is readable and reads the
    /// setting; a Mac whose engine does not answer shows Try again instead of
    /// a row that never fills.
    private func start() async {
        if session == nil {
            guard let client = try? MacConnection.localClient() else {
                connectFailed = true
                return
            }
            session = EngineSettingsSession(api: client)
        }
        connectFailed = false
        await session?.load()
    }

    private func addressBinding(_ settings: EngineSettingsSession) -> Binding<String> {
        Binding(get: { settings.draft.publicURL }, set: { settings.draft.publicURL = $0 })
    }

    private func portBinding(_ settings: EngineSettingsSession) -> Binding<String> {
        Binding(
            get: { settings.draft.tailnetPortText },
            set: { settings.draft.tailnetPortText = $0 }
        )
    }

    /// Why a save did not reach the file, in the owner's words.
    private func failureWords(_ failure: EngineSettingsFailure) -> String {
        switch failure {
        case .runActive:
            return String(localized: "A task is running. Saving would stop it.")
        case .rejected(let rejections):
            return rejections
                .map { [$0.setting, $0.reason].compactMap { $0 }.joined(separator: ": ") }
                .joined(separator: "\n")
        case .other(let text):
            return text
        }
    }
}
