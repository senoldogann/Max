import SwiftUI
import MaxKit

/// Settings → Devices: the same device list as the Mac. The current paired
/// device can unpair itself, which revokes it on maxd and clears the
/// Keychain, returning the app to the pairing screen.
struct DevicesSettingsView: View {

    let connection: IOSConnection
    /// Called after this iPhone unpairs itself.
    let onUnpaired: () -> Void
    /// The way back the root built for this connection; nil while
    /// unpaired or connected.
    let unavailableButton: IOSUnavailableButton?

    @State private var devices: [Device]?
    @State private var failure: String?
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
            .background { MaxTheme.ColorToken.surfaceMuted.color.ignoresSafeArea() }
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
                    Task { await unpair() }
                }
                Button(String(localized: "Cancel"), role: .cancel) {}
            }
            .alert(
                Text(verbatim: String(localized: "Rename device")),
                isPresented: renamePresented
            ) {
                TextField(String(localized: "Device name"), text: $renameText)
                Button(String(localized: "Save")) {
                    Task { await rename() }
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

    /// Renames the device in maxd, then reloads so the row shows the new
    /// name on both apps.
    private func rename() async {
        guard case .connected(let client, _) = connection,
            let device = renaming,
            let name = deviceRenameName(renameText)
        else { return }
        renaming = nil
        do {
            try await client.renameDevice(id: device.id, name: name)
            await load()
        } catch {
            failure = ownerFacingErrorText(for: error)
        }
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
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        card(rows: devices)
                        if currentPairedDevice != nil {
                            unpairButton
                        }
                        if let failure {
                            MaxTheme.verbatim(failure, style: .body, color: .destructive)
                        }
                    }
                    .padding(MaxTheme.Spacing.screenMargin)
                }
                .scrollIndicators(.hidden)
            } else if let failure {
                errorView(failure)
            } else {
                ProgressView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .accessibilityLabel("Loading devices")
            }
        }
    }

    private var currentPairedDevice: Device? {
        devices?.first(where: { $0.current && $0.kind == .paired })
    }

    private var unpairButton: some View {
        Button(role: .destructive) {
            isUnpairPresented = true
        } label: {
            MaxTheme.text("Unpair this iPhone", style: .body, color: .destructive)
                .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                .padding(.vertical, 10)
                .background(MaxTheme.ColorToken.surface.color, in: Capsule())
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
    }

    private func errorView(_ failure: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            MaxTheme.verbatim(failure, style: .body, color: .destructive)
                .textSelection(.enabled)
            Button {
                Task { await load() }
            } label: {
                MaxTheme.text("Try again", style: .body)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.vertical, 10)
                    .background(MaxTheme.ColorToken.surface.color, in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(MaxTheme.Spacing.screenMargin)
    }

    private func load() async {
        guard case .connected(let client, _) = connection else { return }
        do {
            devices = try await client.devices()
            failure = nil
        } catch {
            if !Task.isCancelled {
                failure = ownerFacingErrorText(for: error)
            }
        }
    }

    /// Revokes this device on maxd and clears the Keychain. On failure the
    /// pairing stays, so the owner can try again.
    private func unpair() async {
        guard case .connected(let client, _) = connection,
            let device = currentPairedDevice
        else { return }
        do {
            try await client.revokeDevice(id: device.id)
        } catch {
            failure = ownerFacingErrorText(for: error)
            return
        }
        do {
            try PairedDeviceStore.clear()
        } catch {
            failure = ownerFacingErrorText(for: error)
            return
        }
        onUnpaired()
    }

    private func card(rows: [Device]) -> some View {
        VStack(spacing: 0) {
            ForEach(rows) { row in
                rowContent(row)
                if row.id != rows.last?.id {
                    RowDivider().padding(.leading, MaxTheme.Spacing.screenMargin)
                }
            }
        }
        .background(
            MaxTheme.ColorToken.surface.color,
            in: RoundedRectangle(cornerRadius: MaxTheme.Radius.card, style: .continuous)
        )
    }

    private func rowContent(_ device: Device) -> some View {
        let presentation = deviceRowPresentation(
            for: device, now: Date(), calendar: .current, locale: .current
        )
        return HStack(spacing: 12) {
            presentation.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: MaxTheme.Spacing.rowIconSize, height: MaxTheme.Spacing.rowIconSize)
                .foregroundStyle(MaxTheme.ColorToken.textPrimary.color)
                .frame(width: MaxTheme.Spacing.rowIconColumn, alignment: .leading)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(presentation.nameText, style: .body)
                    .lineLimit(1)
                MaxTheme.verbatim(
                    presentation.subtitleText(
                        thisDeviceText: String(localized: "This device")
                    ),
                    style: .rowSubtitle
                )
                .lineLimit(1)
            }
            Spacer(minLength: 8)
        }
        .frame(minHeight: MaxTheme.Spacing.settingsRowHeight)
        .padding(.horizontal, MaxTheme.Spacing.screenMargin)
        .accessibilityElement(children: .combine)
        .contextMenu {
            Button(String(localized: "Rename")) {
                renameText = device.name
                renaming = device
            }
        }
    }
}
