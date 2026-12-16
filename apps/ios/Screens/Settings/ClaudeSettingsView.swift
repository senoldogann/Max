import SwiftUI
import MaxKit

/// Settings → Claude (task 629): the model and reasoning effort every Claude
/// Code run asks for. The phone reads and saves only these two fields through
/// the device-authenticated `/v1/settings/claude-choice` route; the row is
/// listed only when the engine reports `claude_choice_phone`. The model list
/// and effort filtering come from the same `ClaudeModelChoice` helpers and
/// `provider_models` route the Mac pane uses.
struct ClaudeSettingsView: View {

    let connection: IOSConnection

    @State private var engine: VersionOut?
    @State private var model = ""
    @State private var effort: ClaudeEffort = .default
    @State private var models: [ProviderModel] = []
    @State private var saved: EngineSettings?
    @State private var failure: String?
    @State private var isLoading = true
    @State private var unavailable = false
    @State private var isSaving = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.settingsSectionGap) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
        .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
        .settingsHeader(
            title: ClaudeModelChoice.title,
            buttonIcon: .back,
            buttonLabel: String(localized: "Back"),
            buttonEdge: .leading
        )
        .task(id: connection.token) { await load() }
    }

    @ViewBuilder
    private var content: some View {
        switch connection {
        case .connected:
            if isLoading {
                ProgressView()
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            } else if unavailable {
                SettingsFooter(verbatim: ClaudeModelChoice.unavailableText)
                    .accessibilityIdentifier("settings-claude-unavailable")
            } else {
                SettingsCard {
                    modelRow
                    SettingsDivider()
                    effortRow
                    SettingsDivider()
                    saveRow
                }
                .accessibilityIdentifier("settings-claude-card")
                if let failure {
                    SettingsFooter(verbatim: failure)
                        .accessibilityIdentifier("settings-claude-error")
                } else {
                    SettingsFooter(verbatim: ClaudeModelChoice.footerText)
                }
            }
        default:
            ProgressView()
        }
    }

    private var modelRow: some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            MaxTheme.verbatim(ClaudeModelChoice.modelLabel, style: .body)
            Spacer(minLength: 8)
            Menu {
                Button(ClaudeModelChoice.defaultLabel) { chooseModel("") }
                ForEach(models) { option in
                    Button(ClaudeModelChoice.label(option)) { chooseModel(option.id) }
                }
                if !model.isEmpty, !models.contains(where: { $0.id == model }) {
                    Button(model) { chooseModel(model) }
                }
            } label: {
                HStack(spacing: 4) {
                    MaxTheme.verbatim(modelLabel, style: .body)
                        .lineLimit(1)
                    MaxIcon.chevronsUpDown.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                }
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            .accessibilityIdentifier("settings-claude-model")
        }
        .settingsRowFrame()
    }

    private var effortRow: some View {
        HStack(spacing: MaxTheme.Spacing.settingsRowSpacing) {
            MaxTheme.verbatim(ClaudeModelChoice.effortLabel, style: .body)
            Spacer(minLength: 8)
            Menu {
                ForEach(effortLevels, id: \.rawValue) { level in
                    Button(ClaudeModelChoice.effortName(level)) { effort = level }
                }
            } label: {
                HStack(spacing: 4) {
                    MaxTheme.verbatim(ClaudeModelChoice.effortName(effort), style: .body)
                        .lineLimit(1)
                    MaxIcon.chevronsUpDown.image
                        .renderingMode(.template)
                        .resizable()
                        .scaledToFit()
                        .frame(width: 16, height: 16)
                }
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
            }
            .accessibilityIdentifier("settings-claude-effort")
        }
        .settingsRowFrame()
    }

    private var saveRow: some View {
        HStack {
            Spacer(minLength: 0)
            Button(ClaudeModelChoice.saveLabel) { Task { await save() } }
                .disabled(!isDirty || isSaving)
                .accessibilityIdentifier("settings-claude-save")
            Spacer(minLength: 0)
        }
        .settingsRowFrame()
    }

    private var modelLabel: String {
        guard !model.isEmpty else { return ClaudeModelChoice.defaultLabel }
        if let option = models.first(where: { $0.id == model }) {
            return ClaudeModelChoice.label(option)
        }
        return model
    }

    private var effortLevels: [ClaudeEffort] {
        ClaudeModelChoice.efforts(for: model, in: models)
    }

    private var isDirty: Bool {
        guard let saved else { return false }
        return saved.claudeModel != model || saved.claudeEffort != effort
    }

    private func chooseModel(_ id: String) {
        model = id
        effort = ClaudeModelChoice.effort(
            effort, allowedBy: ClaudeModelChoice.efforts(for: id, in: models)
        )
    }

    private func load() async {
        guard case .connected(let client, _) = connection else { return }
        isLoading = true
        defer { isLoading = false }
        failure = nil
        unavailable = false
        saved = nil
        do {
            let version = try await client.serverInfo()
            guard version.supports(.claudeChoicePhone) else {
                unavailable = true
                return
            }
            let settings = try await client.claudeChoice(engine: version)
            let listed: [ProviderModel]
            if version.supports(.providerModels) {
                listed = try await client.providerModels(
                    providerID: EngineProvider.claudeSubscription.rawValue, engine: version
                )
            } else {
                listed = []
            }
            engine = version
            models = listed
            model = settings.claudeModel
            effort = ClaudeModelChoice.effort(
                settings.claudeEffort,
                allowedBy: ClaudeModelChoice.efforts(for: settings.claudeModel, in: listed)
            )
            saved = settings
        } catch {
            failure = providerModelsErrorText(for: error)
        }
    }

    private func save() async {
        guard case .connected(let client, _) = connection, let engine, !isSaving else { return }
        isSaving = true
        failure = nil
        let settings = EngineSettings(claudeModel: model, claudeEffort: effort)
        do {
            let answer = try await client.saveClaudeChoice(settings, engine: engine)
            model = answer.claudeModel
            effort = answer.claudeEffort
            saved = answer
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
        isSaving = false
    }
}
