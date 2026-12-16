import AppKit
import MaxKit
import SwiftUI

/// Settings → Engine: the provider and, for OpenCode Go, its model, then the
/// iPhone access fields (the public address and the tailnet port). Values come
/// from `GET /v1/settings` and are written with `PUT /v1/settings`; the engine
/// stops after a save and launchd starts it again, so the pane waits for it.
///
/// The rules live in `EngineSettingsDraft`; this view only shows them. The
/// Save button is off while the draft is invalid or unchanged, a value the
/// engine refuses is named with the engine's own reason, and a running task
/// is never stopped without asking.
struct MacEngineSettingsPane: View {
    @State private var session: EngineSettingsSession
    @State private var askingToStopRun = false

    init(client: MaxClient) {
        _session = State(initialValue: EngineSettingsSession(api: client))
    }

    var body: some View {
        Form {
            if let snapshot = session.snapshot {
                if let problem = snapshot.fileProblem {
                    fileProblem(problem)
                }
                engineSection(snapshot)
                iPhoneSection(snapshot)
                saveSection
            } else if let loadError = session.loadError {
                failureRow(loadError) {
                    Task { await session.load() }
                }
            } else {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    MaxTheme.text("Loading settings…", style: .caption)
                }
            }
        }
        .formStyle(.grouped)
        .task { await session.load() }
        .task(id: session.phase) {
            guard session.phase == .restarting else { return }
            await session.awaitRestart(attempts: 30, pause: .seconds(1))
        }
        .onChange(of: session.failure) { _, failure in
            askingToStopRun = failure == .runActive
        }
        .confirmationDialog(
            "A task is running",
            isPresented: $askingToStopRun,
            titleVisibility: .visible
        ) {
            Button(role: .destructive) {
                Task { await session.saveStoppingRun() }
            } label: {
                Text("Save and stop the task")
            }
            .accessibilityIdentifier("engine-save-anyway")
            Button(role: .cancel) {} label: { Text("Cancel") }
        } message: {
            Text("Max restarts to use the new settings, and the running task stops.")
        }
    }

    // MARK: - Engine

    private func engineSection(_ snapshot: EngineSettingsSnapshot) -> some View {
        Section {
            Picker("Provider", selection: $session.draft.provider) {
                Text("Claude subscription").tag(EngineProvider.claudeSubscription)
                Text("OpenCode Go").tag(EngineProvider.opencodeGo)
            }
            .maxPointerCursor()
            .accessibilityIdentifier("engine-provider")
            overrideNote(snapshot, key: .provider)
            Toggle(isOn: $session.draft.instantCommands) {
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(InstantCommandsCopy.title, style: .body)
                    MaxTheme.verbatim(InstantCommandsCopy.caption, style: .caption)
                        .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                }
            }
            .toggleStyle(.maxSwitch)
            .accessibilityIdentifier("settings-instant-commands-toggle")
            overrideNote(snapshot, key: .instantCommands)
            if session.draft.provider == .opencodeGo {
                TextField(
                    "Model", text: $session.draft.opencodeModel,
                    prompt: Text(verbatim: EngineSettingDefaults.opencodeGoModel)
                )
                .accessibilityIdentifier("engine-model")
                overrideNote(snapshot, key: .opencodeGoModel)
            }
        } header: {
            Text("Engine")
        } footer: {
            MaxTheme.text(
                "Max uses this provider for every new task. A model left empty uses Max’s default.",
                style: .caption
            )
        }
    }

    // MARK: - iPhone access

    private func iPhoneSection(_ snapshot: EngineSettingsSnapshot) -> some View {
        Section {
            TextField(
                "Address", text: $session.draft.publicURL,
                prompt: Text(verbatim: "https://your-mac.tailnet-name.ts.net")
            )
            .accessibilityIdentifier("engine-public-url")
            overrideNote(snapshot, key: .publicURL)
            TextField("Port", text: $session.draft.tailnetPortText)
                .accessibilityIdentifier("engine-tailnet-port")
            overrideNote(snapshot, key: .tailnetPort)
            ForEach(Array(session.draft.problems.enumerated()), id: \.offset) { _, problem in
                failureText(draftProblemText(problem))
                    .accessibilityIdentifier("engine-draft-problem")
            }
        } header: {
            Text("iPhone access")
        } footer: {
            MaxTheme.text(
                "Your Mac’s Tailscale address, and the port Tailscale forwards to Max. Ports 443, 10000 and 8770 are not available.",
                style: .caption
            )
        }
    }

    /// Says a value comes from a `MAX_*` variable, which wins over this pane.
    @ViewBuilder
    private func overrideNote(_ snapshot: EngineSettingsSnapshot, key: EngineSettingKey) -> some View {
        if snapshot.source(key) == .environment {
            MaxTheme.text(
                "Set by an environment variable, so a change here is ignored.", style: .caption
            )
        }
    }

    // MARK: - Saving

    private var saveSection: some View {
        Section {
            if let failure = session.failure {
                saveFailure(failure)
            }
            if session.restartFinished {
                MaxTheme.text("Saved. Max restarted with the new settings.", style: .caption)
                    .accessibilityIdentifier("engine-restarted")
            }
            if session.restartFailed {
                failureText(String(localized: "Max did not start again. Open Max again, then try once more."))
            }
            if session.restartUnconfirmed {
                failureText(
                    String(
                        localized:
                            "Saved, but Max could not confirm the restart. The settings shown are the ones Max reports now."
                    )
                )
                .accessibilityIdentifier("engine-restart-unconfirmed")
            }
            if let loadError = session.loadError {
                failureText(loadError)
            }
            HStack(spacing: 12) {
                if session.phase == .saving || session.phase == .restarting {
                    ProgressView().controlSize(.small)
                    MaxTheme.text(
                        session.phase == .saving ? "Saving…" : "Restarting Max…", style: .caption
                    )
                }
                Spacer()
                Button("Revert") { session.discardChanges() }
                    .maxPointerCursor()
                    .disabled(!session.hasChanges || session.phase != .ready)
                    .accessibilityIdentifier("engine-revert")
                Button("Save and restart") {
                    Task { await session.save() }
                }
                .maxPointerCursor()
                .keyboardShortcut(.defaultAction)
                .disabled(!session.hasChanges || session.phase != .ready)
                .accessibilityIdentifier("engine-save")
            }
        }
    }

    @ViewBuilder
    private func saveFailure(_ failure: EngineSettingsFailure) -> some View {
        switch failure {
        case .runActive:
            failureText(String(localized: "A task is running. Saving would stop it."))
        case .rejected(let rejections):
            ForEach(Array(rejections.enumerated()), id: \.offset) { _, rejection in
                // The engine's own reason, named by the setting it refused.
                failureText([rejection.setting, rejection.reason].compactMap { $0 }.joined(separator: ": "))
            }
        case .other(let text):
            failureText(text)
        }
    }

    // MARK: - Pieces

    private func fileProblem(_ problem: EngineSettingProblem) -> some View {
        Section {
            failureText(
                String(localized: "Max ignored its settings file. Saving here replaces it.")
            )
            MaxTheme.verbatim(
                [problem.setting, problem.reason].compactMap { $0 }.joined(separator: ": "),
                style: .caption
            )
        }
    }

    private func failureRow(_ text: String, retry: @escaping () -> Void) -> some View {
        HStack(spacing: 10) {
            MaxIcon.alert.view(size: 16)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 12)
            Button("Try again", action: retry)
                .maxPointerCursor()
                .controlSize(.small)
        }
    }

    private func failureText(_ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            MaxIcon.alert.view(size: 14)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .accessibilityHidden(true)
            MaxTheme.verbatim(text, style: .caption)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The owner's words for a value that cannot be sent.
func draftProblemText(_ problem: EngineSettingsDraftProblem) -> String {
    switch problem {
    case .portMissing:
        return String(localized: "Enter a port.")
    case .portNotANumber:
        return String(localized: "The port must be a number.")
    case .portOutOfRange:
        return String(localized: "The port must be between 1 and 65535.")
    case .portReserved:
        return String(localized: "Choose another port: 443, 10000 and 8770 are not available.")
    case .publicURLNotTailnet:
        return String(
            localized: "The address must start with https:// and end with .ts.net."
        )
    }
}
