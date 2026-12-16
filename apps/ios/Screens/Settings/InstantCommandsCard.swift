import SwiftUI
import MaxKit

/// Settings → Instant commands (task 698): the engine's
/// `instant_commands` switch, shown only when the version answer
/// reports `message_source`, so an older engine is never asked for a
/// route it does not have. Flipping it saves through the engine,
/// which restarts to apply the new value; a refusal (a run is
/// active) puts the switch back and says why.
struct InstantCommandsCard: View {

    let client: MaxClient

    @State private var engine: VersionOut?
    @State private var isOn: Bool?
    @State private var isSaving = false
    @State private var failureText: String?

    var body: some View {
        Group {
            if let isOn {
                VStack(alignment: .leading, spacing: 0) {
                    SettingsCard {
                        Toggle(isOn: binding(isOn)) {
                            MaxTheme.verbatim(InstantCommandsCopy.title, style: .body)
                        }
                        .toggleStyle(.maxSwitch)
                        .disabled(isSaving)
                        .settingsRowFrame()
                        .accessibilityIdentifier("settings-instant-commands-toggle")
                    }
                    SettingsFooter(verbatim: failureText ?? InstantCommandsCopy.caption)
                }
            }
        }
        .task { await load() }
    }

    private func binding(_ current: Bool) -> Binding<Bool> {
        Binding(get: { isOn ?? current }, set: { value in
            isOn = value
            Task { await save(value) }
        })
    }

    private func load() async {
        guard let info = try? await client.serverInfo(), info.messageSource == true,
              let value = try? await client.instantCommands(engine: info)
        else { return }
        engine = info
        isOn = value.isOn
    }

    private func save(_ value: Bool) async {
        guard let engine, !isSaving else { return }
        isSaving = true
        failureText = nil
        do {
            _ = try await client.setInstantCommands(value, engine: engine)
        } catch {
            isOn = !value
            failureText = ownerFacingErrorText(for: error)
        }
        isSaving = false
    }
}
