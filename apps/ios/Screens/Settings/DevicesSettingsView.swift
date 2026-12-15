import Foundation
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
                    Task { await startUnpair() }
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
                    if let retry = stepFailure.step {
                        MaxInlineError(
                            message: stepFailure.message,
                            action: MaxStateAction(
                                title: "Try again", isRunning: isRetryingStep,
                                perform: { Task { await run(retry) } }
                            )
                        )
                    } else {
                        MaxTheme.verbatim(stepFailure.message, style: .caption, color: .destructive)
                    }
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

    /// Capture the exact pairing before making the first request. A retry
    /// keeps this target even if the device list or connection has changed.
    private func startUnpair() async {
        guard let device = currentPairedDevice, case .connected(let client, _) = connection else { return }
        do {
            guard let captured = try PairedDeviceStore.load(), captured.deviceID == device.id,
                client.matchesPairing(captured)
            else {
                stepFailure = DeviceStepFailure(step: nil, message: IOSConnection.pairingNotRemovedReason)
                return
            }
            await run(.unpair(captured))
        } catch {
            stepFailure = DeviceStepFailure(step: nil, message: ownerFacingErrorText(for: error))
        }
    }

    private func run(_ step: DeviceStep) async {
        guard !isRetryingStep else { return }
        isRetryingStep = true
        defer { isRetryingStep = false }
        do {
            switch step {
            case .rename(let id, let name):
                guard case .connected(let client, _) = connection else { return }
                try await client.renameDevice(id: id, name: name)
                stepFailure = nil
                await load()
            case .unpair(let captured):
                guard case .connected(let client, _) = connection, client.matchesPairing(captured),
                    try PairedDeviceStore.load() == captured
                else {
                    stepFailure = DeviceStepFailure(step: nil, message: IOSConnection.pairingNotRemovedReason)
                    return
                }
                try await unpair(captured, client: client)
            case .forgetPairing(let captured):
                try forgetPairing(captured)
            }
        } catch let failure as ForgetPairingFailure {
            // maxd already refused or removed this credential; retry only local cleanup.
            stepFailure = DeviceStepFailure(
                step: .forgetPairing(failure.captured), message: ownerFacingErrorText(for: failure.underlying)
            )
        } catch {
            stepFailure = DeviceStepFailure(step: step, message: ownerFacingErrorText(for: error))
        }
    }

    private func unpair(_ captured: PairedCredentials, client: MaxClient) async throws {
        let error: (any Error)?
        do {
            try await client.revokeDevice(id: captured.deviceID)
            error = nil
        } catch let failure {
            error = failure
        }
        let outcome = unpairOutcome(for: error)
        switch outcome {
        case .forget:
            try forgetPairing(captured)
        case .retry, .failed:
            if let error {
                let retry = outcome == .retry ? DeviceStep.unpair(captured) : nil
                stepFailure = DeviceStepFailure(step: retry, message: ownerFacingErrorText(for: error))
            }
        }
    }

    /// The compare and clear are one store operation. After a partial
    /// local clear with the token gone it is already safe to leave; a
    /// complete different pairing must remain untouched.
    private func forgetPairing(_ captured: PairedCredentials) throws {
        do {
            let removed = try PairedDeviceStore.clear(matching: captured)
            if !removed, try PairedDeviceStore.load() != nil {
                stepFailure = DeviceStepFailure(step: nil, message: IOSConnection.pairingNotRemovedReason)
                return
            }
        } catch {
            throw ForgetPairingFailure(captured: captured, underlying: error)
        }
        stepFailure = nil
        onUnpaired()
    }
}

/// A step on the Devices page that can fail and be tried again.
enum DeviceStep: Equatable {
    case rename(id: Int, name: String)
    /// Revoke this iPhone on maxd, then forget the pairing here.
    case unpair(PairedCredentials)
    /// maxd revoked this iPhone but the Keychain still holds its pairing.
    case forgetPairing(PairedCredentials)
}

/// A failed step and the owner-facing sentence for it.
struct DeviceStepFailure: Equatable {
    let step: DeviceStep?
    let message: String
}

/// The Keychain refused to forget a pairing maxd already revoked.
private struct ForgetPairingFailure: Error {
    let captured: PairedCredentials
    let underlying: any Error
}
