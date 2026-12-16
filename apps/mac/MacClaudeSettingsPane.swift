import MaxKit
import SwiftUI

/// Mac Settings → Claude: the model and reasoning effort every Claude Code
/// run asks for, read from and saved to the engine's own settings file.
///
/// The engine holds the value, so this pane only shows what `GET /v1/settings`
/// answers and saves with `PUT /v1/settings/claude`; that write stops maxd so launchd
/// starts it again with the new values, which the footer says before saving.
struct MacClaudeSettingsPane: View {
    let client: MaxClient

    @State private var model = ""
    @State private var effort: ClaudeEffort = .default
    @State private var saved: EngineSettings?
    @State private var failure: String?
    @State private var isLoading = true
    @State private var unavailable = false
    @State private var isSaving = false
    @State private var restarted = false

    var body: some View {
        Form {
            if isLoading {
                ProgressView()
                    .frame(maxWidth: .infinity)
            } else if unavailable {
                Text("Update Max on this Mac to change Claude’s model and effort.")
            } else {
                Section {
                    TextField("Model", text: $model, prompt: Text("Claude Code’s default"))
                        .accessibilityIdentifier("settings-claude-model")
                    Picker("Reasoning effort", selection: $effort) {
                        ForEach(ClaudeEffort.offered, id: \.rawValue) { level in
                            Text(verbatim: effortName(level)).tag(level)
                        }
                    }
                    .pickerStyle(.menu)
                    .maxPointerCursor()
                    .accessibilityIdentifier("settings-claude-effort")
                } footer: {
                    MaxTheme.text(
                        "An alias such as sonnet, opus or haiku, or a full model name. Empty keeps the model Claude Code picks. Max never switches to another model by itself: an unavailable one fails that run.",
                        style: .caption
                    )
                }
                Section {
                    HStack {
                        if let failure {
                            MaxTheme.verbatim(failure, style: .caption)
                        } else if restarted {
                            MaxTheme.text("Saved. Max is restarting to apply it.", style: .caption)
                        }
                        Spacer()
                        if saved == nil, failure != nil {
                            Button("Try again") { Task { await load() } }
                                .maxPointerCursor()
                                .accessibilityIdentifier("settings-claude-retry")
                        } else {
                            Button("Save") { Task { await save() } }
                                .maxPointerCursor()
                                .keyboardShortcut(.defaultAction)
                                .disabled(!isDirty || isSaving)
                                .accessibilityIdentifier("settings-claude-save")
                        }
                    }
                }
            }
        }
        .formStyle(.grouped)
        .task { await load() }
    }

    /// The value on screen differs from the last one the engine confirmed.
    private var isDirty: Bool {
        guard let saved else { return false }
        return saved.claudeModel != trimmedModel || saved.claudeEffort != effort
    }

    private var trimmedModel: String {
        model.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func effortName(_ level: ClaudeEffort) -> String {
        switch level {
        case .default: return String(localized: "Default")
        case .low: return String(localized: "Low")
        case .medium: return String(localized: "Medium")
        case .high: return String(localized: "High")
        case .unknown(let raw): return raw
        }
    }

    private func load() async {
        isLoading = true
        defer { isLoading = false }
        failure = nil
        unavailable = false
        do {
            let version = try await client.serverInfo()
            guard version.supports(.claudeModelChoice) else {
                unavailable = true
                return
            }
            let settings = try await client.claudeSettings()
            model = settings.claudeModel
            effort = settings.claudeEffort
            saved = settings
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
    }

    private func save() async {
        isSaving = true
        failure = nil
        restarted = false
        let settings = EngineSettings(claudeModel: trimmedModel, claudeEffort: effort)
        do {
            try await client.saveClaudeSettings(settings)
            model = settings.claudeModel
            saved = settings
            restarted = true
        } catch let MaxClientError.http(statusCode, _) where statusCode == 409 {
            // The engine refuses a settings write while a run is active.
            failure = String(
                localized: "Max is working right now. Stop it or wait for it to finish, then save."
            )
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isSaving = false
    }
}
