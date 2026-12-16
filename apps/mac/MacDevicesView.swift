import AppKit
import MaxKit
import SwiftUI

/// Settings → Devices: every device that can use Max, each with an
/// options menu (Rename, and Revoke for the paired ones), and the button
/// that opens the pairing sheet.
///
/// The list loads when the pane appears and again whenever Max comes
/// forward, so a phone paired or revoked elsewhere shows without a
/// refresh button. Confirming a pending pairing belongs to
/// `PairingNotifier`, which asks app-wide.
struct MacDevicesSection: View {
    @State private var session: DevicesSession
    @State private var showingPairing = false
    @State private var revoking: Device?
    @State private var renaming: Device?
    @State private var renameText = ""
    /// Switches Settings to the Engine pane, where the iPhone address is set.
    private let showEngineSettings: () -> Void

    init(client: MaxClient, showEngineSettings: @escaping () -> Void) {
        self.showEngineSettings = showEngineSettings
        _session = State(initialValue: DevicesSession(client: client))
    }

    var body: some View {
        Section {
            rows
        } header: {
            Text("Devices that can use Max")
        } footer: {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                MaxTheme.text(
                    "Paired iPhones use Max from anywhere through Tailscale.", style: .caption
                )
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 12)
                Button("Pair an iPhone…") {
                    session.endPairingSheet()
                    showingPairing = true
                }
                .maxPointerCursor()
                .accessibilityIdentifier("devices-pair-iphone")
            }
        }
        .task { await session.load() }
        .onReceive(
            NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
        ) { _ in
            Task { await session.load() }
        }
        // The sheet reloads only every few seconds while open, so a device
        // approved just before Done would otherwise stay missing from the list.
        .sheet(isPresented: $showingPairing, onDismiss: {
            session.endPairingSheet()
            reloadAfterPairing()
        }) {
            MacPairingSheet(session: session, showEngineSettings: showEngineSettings)
        }
        .confirmationDialog(
            revokeTitle,
            isPresented: revokePresented,
            titleVisibility: .visible,
            presenting: revoking
        ) { device in
            Button(role: .destructive) {
                Task { await session.revoke(id: device.id) }
            } label: {
                Text("Revoke")
            }
            .accessibilityIdentifier("device-revoke-confirm")
            Button(role: .cancel) {} label: { Text("Cancel") }
        } message: { _ in
            Text("This device will no longer be able to use Max.")
        }
        .alert(
            Text(verbatim: String(localized: "Rename device")),
            isPresented: renamePresented
        ) {
            TextField(String(localized: "Device name"), text: $renameText)
            Button(String(localized: "Save")) {
                if let device = renaming {
                    Task { await session.rename(id: device.id, name: renameText) }
                }
            }
            .disabled(deviceRenameName(renameText) == nil)
            Button(String(localized: "Cancel"), role: .cancel) {}
        }
    }

    @ViewBuilder
    private var rows: some View {
        if !session.hasLoaded && session.errorText == nil {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                MaxTheme.text("Loading devices…", style: .caption)
            }
        } else if session.hasLoaded && session.devices.isEmpty {
            MaxTheme.text("No devices yet.", style: .caption)
        }
        ForEach(session.devices) { device in
            deviceRow(device)
        }
        if let errorText = session.errorText {
            HStack(spacing: 10) {
                MaxIcon.alert.view(size: 16)
                    .foregroundStyle(MaxTheme.ColorToken.destructive.color)
                    .accessibilityHidden(true)
                MaxTheme.verbatim(errorText, style: .caption)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 12)
                Button("Try again") {
                    Task { await session.load() }
                }
                .maxPointerCursor()
                .controlSize(.small)
                .disabled(session.isLoading)
            }
        }
    }

    private func deviceRow(_ device: Device) -> some View {
        let row = deviceRowPresentation(
            for: device, now: .now, calendar: .current, locale: .current
        )
        return HStack(spacing: 10) {
            row.icon.view(size: 18)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(row.nameText, style: .body)
                MaxTheme.verbatim(macDeviceSubtitle(device: device, row: row), style: .caption)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 12)
            if session.revokingIDs.contains(device.id) {
                ProgressView().controlSize(.small)
            }
            Menu {
                deviceActions(device, canRevoke: row.canRevoke)
            } label: {
                MaxIcon.more.view(size: 16)
            }
            .menuStyle(.borderlessButton)
            .maxPointerCursor()
            .menuIndicator(.hidden)
            .fixedSize()
            .disabled(session.revokingIDs.contains(device.id))
            .accessibilityLabel(
                Text(verbatim: String(format: String(localized: "Options for %@"), device.name))
            )
            .accessibilityIdentifier("device-options-\(device.id)")
        }
        .contextMenu {
            deviceActions(device, canRevoke: row.canRevoke)
        }
    }

    /// Rename for every device; Revoke only for the paired ones.
    @ViewBuilder
    private func deviceActions(_ device: Device, canRevoke: Bool) -> some View {
        Button("Rename…") {
            renameText = device.name
            renaming = device
        }
        if canRevoke {
            Divider()
            Button("Revoke…", role: .destructive) {
                revoking = device
            }
            .accessibilityIdentifier("device-revoke")
        }
    }

    /// Reloads the list once the pairing sheet closes.
    private func reloadAfterPairing() {
        Task { await session.load() }
    }

    /// The confirmation's title, with the device name verbatim: the name is
    /// an argument to the localized format, never a catalog key itself.
    private var revokeTitle: Text {
        guard let revoking else { return Text("Revoke") }
        return Text(
            verbatim: String(format: String(localized: "Revoke “%@”?"), revoking.name)
        )
    }

    private var revokePresented: Binding<Bool> {
        Binding(
            get: { revoking != nil },
            set: { isPresented in
                if !isPresented { revoking = nil }
            }
        )
    }

    private var renamePresented: Binding<Bool> {
        Binding(
            get: { renaming != nil },
            set: { isPresented in
                if !isPresented { renaming = nil }
            }
        )
    }
}

/// The line under a device's name on the Mac: "This Mac" for the Mac
/// itself, whose last-seen time means nothing to the owner sitting at it;
/// when a paired device was last seen, or that it never was. A device
/// that holds a proof key gains "Can approve": it can approve permission
/// changes.
func macDeviceSubtitle(device: Device, row: DeviceRowPresentation) -> String {
    let base: String
    switch device.kind {
    case .local:
        base = row.kindText
    case .paired, .unknown:
        if device.lastSeenAt != nil {
            base = String(localized: "Last seen \(row.lastSeenText)")
        } else {
            base = row.lastSeenText
        }
    }
    guard row.canApprove else { return base }
    return base + " · " + String(localized: "Can approve")
}
