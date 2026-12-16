import MaxKit
import SwiftUI

/// Mac Settings → Claude: the model and reasoning effort every Claude Code
/// run asks for, read from and saved to the engine's own settings file.
///
/// The engine holds the value, so this pane only shows what `GET /v1/settings`
/// answers and saves with `PUT /v1/settings/claude`; that write stops maxd so launchd
/// starts it again with the new values, which the footer says before saving.
/// With `provider_models` the model is a picker fed by
/// `GET /v1/providers/claude-subscription/models` and the effort picker lists
/// only that model's efforts; an older engine keeps the text field and the
/// standard efforts. A 502 from the model list shows the engine's reason and
/// Try again, never a fallback list.
struct MacClaudeSettingsPane: View {
    let client: MaxClient

    @State private var model = ""
    @State private var effort: ClaudeEffort = .default
    @State private var models: [ProviderModel] = []
    @State private var usesModelPicker = false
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
            } else if saved == nil, let failure {
                Section {
                    MaxTheme.verbatim(failure, style: .caption)
                    Button("Try again") { Task { await load(refreshModels: true) } }
                        .maxPointerCursor()
                        .accessibilityIdentifier("settings-claude-retry")
                }
            } else {
                Section {
                    modelField
                    Picker("Reasoning effort", selection: $effort) {
                        ForEach(effortLevels, id: \.rawValue) { level in
                            Text(verbatim: effortName(level)).tag(level)
                        }
                    }
                    .pickerStyle(.menu)
                    .maxPointerCursor()
                    .accessibilityIdentifier("settings-claude-effort")
                } footer: {
                    MaxTheme.verbatim(ClaudeModelChoice.footerText, style: .caption)
                }
                Section {
                    HStack {
                        if let failure {
                            MaxTheme.verbatim(failure, style: .caption)
                        } else if restarted {
                            MaxTheme.text("Saved. Max is restarting to apply it.", style: .caption)
                        }
                        Spacer()
                        Button("Save") { Task { await save() } }
                            .maxPointerCursor()
                            .keyboardShortcut(.defaultAction)
                            .disabled(!isDirty || isSaving)
                            .accessibilityIdentifier("settings-claude-save")
                    }
                }
            }
        }
        .formStyle(.grouped)
        .task { await load(refreshModels: false) }
        .onChange(of: model) { _, newValue in
            guard usesModelPicker else { return }
            effort = ClaudeModelChoice.effort(
                effort, allowedBy: ClaudeModelChoice.efforts(for: newValue, in: models)
            )
        }
    }

    @ViewBuilder
    private var modelField: some View {
        if usesModelPicker {
            Picker("Model", selection: $model) {
                Text(verbatim: ClaudeModelChoice.defaultLabel)
                    .tag(ClaudeModelChoice.defaultID)
                ForEach(models) { option in
                    Text(verbatim: ClaudeModelChoice.label(option)).tag(option.id)
                }
                // A saved model the route no longer names stays visible
                // instead of leaving the picker blank.
                if !model.isEmpty, !models.contains(where: { $0.id == model }) {
                    Text(verbatim: model).tag(model)
                }
            }
            .pickerStyle(.menu)
            .maxPointerCursor()
            .accessibilityIdentifier("settings-claude-model")
        } else {
            TextField(
                "Model", text: $model,
                prompt: Text(verbatim: ClaudeModelChoice.defaultLabel)
            )
                .accessibilityIdentifier("settings-claude-model")
        }
    }

    /// The effort levels the model picker offers for the current choice.
    private var effortLevels: [ClaudeEffort] {
        usesModelPicker
            ? ClaudeModelChoice.efforts(for: model, in: models)
            : ClaudeEffort.offered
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

    private func load(refreshModels: Bool) async {
        isLoading = true
        defer { isLoading = false }
        failure = nil
        unavailable = false
        saved = nil
        do {
            let version = try await client.serverInfo()
            guard version.supports(.claudeModelChoice) else {
                unavailable = true
                return
            }
            let settings = try await client.claudeSettings()
            let picker = version.supports(.providerModels)
            let listed: [ProviderModel]
            if picker {
                listed = try await client.providerModels(
                    providerID: EngineProvider.claudeSubscription.rawValue,
                    refresh: refreshModels, engine: version
                )
            } else {
                listed = []
            }
            usesModelPicker = picker
            models = listed
            model = settings.claudeModel
            effort = picker
                ? ClaudeModelChoice.effort(
                    settings.claudeEffort,
                    allowedBy: ClaudeModelChoice.efforts(
                        for: settings.claudeModel, in: listed
                    )
                )
                : settings.claudeEffort
            saved = settings
        } catch {
            failure = providerModelsErrorText(for: error)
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
