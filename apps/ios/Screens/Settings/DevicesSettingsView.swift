import SwiftUI
import MaxKit

/// Settings → Devices: the same device list as the Mac, worded from the
/// phone's side. Each row has an options button to rename it. The current
/// paired device can unpair itself from its own card under the list, which
/// revokes it on maxd and clears the Keychain, returning the app to the
/// pairing screen.
///
/// A load that fails with nothing on screen is a full-area state; a rename
/// or unpair that fails keeps the list and shows one inline error under the
/// header whose Try again repeats that step.
struct DevicesSettingsView: View {

    let connection: IOSConnection
    /// Called after this iPhone unpairs itself.
    let onUnpaired: () -> Void
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    @State private var devices: [Device]?
    @State private var loadFailure: String?
    @State private var isLoading = false
    @State private var stepFailure: DeviceStepFailure?
    @State private var isRetryingStep = false
    @State private var isUnpairPresented = false
    @State private var renaming: Device?
    @State private var renameText = ""

    init(
        connection: IOSConnection,
        onUnpaired: @escaping () -> Void,
        unavailableButton: IOSUnavailableButton?
    ) {
        self.connection = connection
        self.onUnpaired = onUnpaired
        self.unavailableButton = unavailableButton
    }

    var body: some View {
        content
            .background { MaxTheme.ColorToken.groupedBackground.color.ignoresSafeArea() }
            .environment(\.maxStateFill, .groupedSurface)
            .settingsHeader(
                title: String(localized: "Devices"),
                buttonIcon: .back,
                buttonLabel: String(localized: "Back"),
                buttonEdge: .leading
            )
            // Reloads when the connection's client changes, so a
            // reconnect tapped on this page loads the devices instead of
            // leaving the spinner up.
            .task(id: connection.token) { await load() }
            .alert(
                Text(verbatim: String(localized: "Unpair this iPhone?")),
                isPresented: $isUnpairPresented
            ) {
                Button(String(localized: "Unpair this iPhone"), role: .destructive) {
                    Task { await run(.unpair) }
                }
                Button(String(localized: "Cancel"), role: .cancel) {}
            } message: {
                Text(
                    verbatim: String(
                        localized: "Max on your Mac will stop accepting this iPhone. You can pair it again from the Mac."
                    )
                )
            }
            .alert(
                Text(verbatim: String(localized: "Rename device")),
                isPresented: renamePresented
            ) {
                TextField(String(localized: "Device name"), text: $renameText)
                Button(String(localized: "Save")) {
                    submitRename()
                }
                .disabled(deviceRenameName(renameText) == nil)
                Button(String(localized: "Cancel"), role: .cancel) {}
            }
    }

    private var renamePresented: Binding<Bool> {
        Binding(
            get: { renaming != nil },
            set: { isPresented in
                if !isPresented { renaming = nil }
            }
        )
    }

    @ViewBuilder
    private var content: some View {
        switch connection {
        case .offline(_, let reason), .unavailable(let reason, _):
            IOSUnavailableView(
                title: connection.unavailableTitle, reason: reason, button: unavailableButton
            )
        case .unpaired:
            IOSUnavailableView(
                title: nil,
                reason: String(localized: "Pair this iPhone with Max on your Mac."),
                button: nil
            )
        case .connected:
            if let devices {
                list(devices)
            } else if let loadFailure {
                ScrollView {
                    MaxStateView(
                        icon: .alert,
                        title: "Couldn’t load devices",
                        failure: loadFailure,
                        action: MaxStateAction(
                            title: "Try again", isRunning: isLoading,
                            perform: { Task { await load() } }
                        )
                    )
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                }
                .scrollIndicators(.hidden)
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel("Loading devices")
            }
        }
    }

    private func list(_ devices: [Device]) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: MaxTheme.Spacing.settingsSectionGap) {
                if let stepFailure {
                    MaxInlineError(
                        message: stepFailure.message,
                        action: MaxStateAction(
                            title: "Try again", isRunning: isRetryingStep,
                            perform: { Task { await run(stepFailure.step) } }
                        )
                    )
                }
                SettingsCard {
                    ForEach(devices) { device in
                        DeviceSettingsRow(device: device) {
                            renameText = device.name
                            renaming = device
                        }
                        if device.id != devices.last?.id {
                            SettingsDivider()
                        }
                    }
                }
                if currentPairedDevice != nil {
                    unpairCard
                }
            }
            .padding(.horizontal, MaxTheme.Spacing.screenMargin)
            .padding(.bottom, MaxTheme.Spacing.screenMargin)
        }
        .scrollIndicators(.hidden)
        .scrollEdgeEffectStyle(.soft, for: .top)
    }

    private var currentPairedDevice: Device? {
        devices?.first(where: { $0.current && $0.kind == .paired })
    }

    /// The destructive action as its own one-row card, a section below the
    /// list, the way iOS settings place a reset or sign-out row.
    private var unpairCard: some View {
        SettingsCard {
            Button(role: .destructive) {
                isUnpairPresented = true
            } label: {
                MaxTheme.text("Unpair this iPhone", style: .body, color: .destructiveText)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .settingsRowFrame()
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
    }

    private func load() async {
        guard case .connected(let client, _) = connection else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            devices = try await client.devices()
            loadFailure = nil
        } catch {
            if !Task.isCancelled {
                loadFailure = ownerFacingErrorText(for: error)
            }
        }
    }

    private func submitRename() {
        guard let device = renaming, let name = deviceRenameName(renameText) else { return }
        renaming = nil
        Task { await run(.rename(id: device.id, name: name)) }
    }

    /// Runs one step against maxd, keeping the list on screen. A failure
    /// stays as the inline error, whose Try again runs the same step.
    private func run(_ step: DeviceStep) async {
        guard case .connected(let client, _) = connection else { return }
        isRetryingStep = true
        defer { isRetryingStep = false }
        do {
            switch step {
            case .rename(let id, let name):
                try await client.renameDevice(id: id, name: name)
                stepFailure = nil
                await load()
            case .unpair:
                guard let device = currentPairedDevice else { return }
                try await client.revokeDevice(id: device.id)
                try await forgetPairing()
            case .forgetPairing:
                try await forgetPairing()
            }
        } catch let failure as ForgetPairingFailure {
            // maxd already revoked this iPhone; only the Keychain is left.
            stepFailure = DeviceStepFailure(
                step: .forgetPairing, message: ownerFacingErrorText(for: failure.underlying)
            )
        } catch {
            stepFailure = DeviceStepFailure(step: step, message: ownerFacingErrorText(for: error))
        }
    }

    /// Clears the Keychain after maxd revoked this iPhone, then hands the
    /// app back to the pairing screen.
    private func forgetPairing() async throws {
        do {
            try PairedDeviceStore.clear()
        } catch {
            throw ForgetPairingFailure(underlying: error)
        }
        stepFailure = nil
        onUnpaired()
    }
}

/// A step on the Devices page that can fail and be tried again.
enum DeviceStep: Equatable {
    case rename(id: Int, name: String)
    /// Revoke this iPhone on maxd, then forget the pairing here.
    case unpair
    /// maxd revoked this iPhone but the Keychain still holds its pairing.
    case forgetPairing
}

/// A failed step and the owner-facing sentence for it.
struct DeviceStepFailure: Equatable {
    let step: DeviceStep
    let message: String
}

/// The Keychain refused to forget a pairing maxd already revoked.
private struct ForgetPairingFailure: Error {
    let underlying: any Error
}
