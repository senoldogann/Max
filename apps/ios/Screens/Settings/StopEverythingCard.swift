import SwiftUI
import MaxKit

/// Settings → Stop everything: the kill switch, as its own destructive
/// card a section below the settings cards, like Unpair in Devices.
/// Asking first (an alert, not a sheet) because stopping every run is
/// hard to undo; stopping then sends `POST /v1/runs/stop` and says how
/// many tasks it stopped, or that nothing was running. Schedules keep
/// their own state: the hold on the Schedules screen pauses future
/// starts, this ends work already running.
struct StopEverythingCard: View {

    let client: MaxClient

    @State private var isConfirmingStop = false
    @State private var isStopping = false
    @State private var resultText: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SettingsCard {
                Button(role: .destructive) {
                    isConfirmingStop = true
                } label: {
                    MaxTheme.text("Stop everything", style: .body, color: .destructiveText)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .settingsRowFrame()
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(isStopping)
                .accessibilityIdentifier("settings-stop-everything")
            }
            if let resultText {
                SettingsFooter(verbatim: resultText)
            }
        }
        .alert(
            Text(verbatim: String(localized: "Stop everything?")),
            isPresented: $isConfirmingStop
        ) {
            Button(String(localized: "Stop everything"), role: .destructive) {
                Task { await stopEverything() }
            }
            Button(String(localized: "Cancel"), role: .cancel) {}
        } message: {
            Text(
                verbatim: String(
                    localized: "Every task in flight will stop. Schedules keep their own on/off state."
                )
            )
        }
    }

    private func stopEverything() async {
        guard !isStopping else { return }
        isStopping = true
        resultText = nil
        do {
            let stopped = try await client.stopAllRuns()
            resultText =
                stopped.isEmpty
                ? String(localized: "Nothing was running.")
                : String(localized: "Stopped \(stopped.count) tasks.")
        } catch {
            resultText = ownerFacingErrorText(for: error)
        }
        isStopping = false
    }
}
