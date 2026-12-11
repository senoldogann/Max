import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins
import MaxKit
import SwiftUI

/// Settings → Devices: every device that can use Max, with Revoke for the
/// paired ones, and the sheet that pairs an iPhone by QR code.
///
/// The section connects on its own, like the permissions section above it,
/// so Settings works whether or not the main window is open. Confirming a
/// pending pairing belongs to `PairingNotifier`, which asks app-wide.
struct MacDevicesSection: View {
    @State private var session: DevicesSession?
    @State private var issue: String?
    @State private var showingPairing = false
    @State private var revoking: Device?
    @State private var renaming: Device?
    @State private var renameText = ""

    var body: some View {
        Group {
            if let session {
                deviceRows(session)
                if let errorText = session.errorText {
                    MaxTheme.verbatim(errorText, style: .caption, color: .destructive)
                }
                HStack {
                    Button("Pair an iPhone") {
                        showingPairing = true
                    }
                    Button("Refresh", systemImage: "arrow.clockwise") {
                        Task { await refresh(session) }
                    }
                    .disabled(session.isLoading)
                    if session.isLoading {
                        ProgressView().accessibilityLabel("Loading devices")
                    }
                }
            } else if let issue {
                MaxTheme.verbatim(issue, style: .caption, color: .destructive)
                Button("Refresh", systemImage: "arrow.clockwise") {
                    Task { await connect() }
                }
            } else {
                ProgressView().accessibilityLabel("Loading devices")
            }
        }
        .task { await connect() }
        // The sheet reloads only every few seconds while open, so a device
        // approved just before Done would otherwise stay missing from the list.
        .sheet(isPresented: $showingPairing, onDismiss: reloadAfterPairing) {
            if let session {
                MacPairingSheet(session: session)
            }
        }
        .confirmationDialog(
            revokeTitle,
            isPresented: revokePresented,
            titleVisibility: .visible,
            presenting: revoking
        ) { device in
            Button(role: .destructive) {
                Task { await session?.revoke(id: device.id) }
            } label: {
                Text("Revoke")
            }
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
                    Task { await session?.rename(id: device.id, name: renameText) }
                }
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
    private func deviceRows(_ session: DevicesSession) -> some View {
        if session.hasLoaded && session.devices.isEmpty {
            MaxTheme.text("No devices yet.", style: .rowSubtitle, color: .textSecondary)
        }
        ForEach(session.devices) { device in
            deviceRow(device, session: session)
        }
    }

    private func deviceRow(_ device: Device, session: DevicesSession) -> some View {
        let row = deviceRowPresentation(
            for: device, now: .now, calendar: .current, locale: .current
        )
        return HStack(spacing: 10) {
            row.icon.image
                .renderingMode(.template)
                .resizable()
                .scaledToFit()
                .frame(width: 20, height: 20)
                .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                MaxTheme.verbatim(row.nameText, style: .body)
                MaxTheme.verbatim(
                    row.subtitleText(thisDeviceText: String(localized: "This device")),
                    style: .caption,
                    color: .textSecondary
                )
            }
            .accessibilityElement(children: .combine)
            Spacer()
            if row.canRevoke {
                Button("Revoke", role: .destructive) {
                    revoking = device
                }
                .disabled(session.revokingIDs.contains(device.id))
                .accessibilityLabel(
                    Text(
                        verbatim: String(
                            format: String(localized: "Revoke %@"), device.name
                        )
                    )
                )
            }
        }
        .contextMenu {
            Button(String(localized: "Rename")) {
                renameText = device.name
                renaming = device
            }
        }
    }

    /// Reloads the list once the pairing sheet closes.
    private func reloadAfterPairing() {
        guard let session else { return }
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

    /// Connects with a fresh client, reading maxd's current token, and loads
    /// the list.
    private func connect() async {
        issue = nil
        if case .ready(_, _, _, _, let client) = await MacConnection.connect() {
            let session = DevicesSession(client: client)
            self.session = session
            await session.load()
        } else {
            session = nil
            issue = String(localized: "Couldn’t connect to Max. Open Max and try again.")
        }
    }

    /// Reloads the list, and reconnects when that fails: maxd may have
    /// restarted with a new token since this section connected.
    private func refresh(_ session: DevicesSession) async {
        await session.load()
        if session.errorText != nil {
            await connect()
        }
    }
}

/// The pairing sheet: a QR code of the one-time code, its countdown, and a
/// button for a fresh code. While it is open it reloads the device list
/// every five seconds, so a phone the owner just paired appears behind it;
/// the confirmation itself is `PairingNotifier`'s app-wide alert.
private struct MacPairingSheet: View {
    let session: DevicesSession
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 16) {
            MaxTheme.text("Pair an iPhone", style: .sheetTitle)
            content
            HStack {
                Button("New code") {
                    Task { await session.createPairingCode() }
                }
                .disabled(session.isCreatingCode)
                Button("Done") {
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(24)
        .frame(minWidth: 340)
        .task {
            await session.createPairingCode()
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(5))
                await session.load()
            }
        }
    }

    @ViewBuilder
    private var content: some View {
        if let code = session.pairingCode {
            if let url = code.url {
                if let payload = pairingURL(url: url, code: code.code) {
                    qrCode(payload: payload)
                    MaxTheme.text(
                        "Scan this code with Max on your iPhone.",
                        style: .rowSubtitle,
                        color: .textSecondary
                    )
                } else {
                    MaxTheme.text(
                        "Max returned an address that cannot be used for pairing.",
                        style: .body,
                        color: .destructive
                    )
                }
            } else {
                MaxTheme.text(
                    "Set up Tailscale on this Mac first.",
                    style: .body,
                    color: .textSecondary
                )
            }
            countdown(code)
        } else if session.isCreatingCode {
            ProgressView().accessibilityLabel("Creating a pairing code")
        } else if let errorText = session.errorText {
            MaxTheme.verbatim(errorText, style: .body, color: .destructive)
        }
    }

    private func countdown(_ code: PairingCode) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            if let expiresAt = pairingCodeExpiryDate(code) {
                MaxTheme.verbatim(
                    pairingCountdownText(
                        expiresAt: expiresAt, now: context.date, locale: .current
                    ),
                    style: .caption,
                    color: pairingCodeIsExpired(code, now: context.date)
                        ? .destructive : .textSecondary
                )
            }
        }
    }

    private func qrCode(payload: String) -> some View {
        Group {
            if let image = qrImage(payload: payload) {
                Image(nsImage: image)
                    .interpolation(.none)
                    .resizable()
                    .frame(width: 240, height: 240)
                    .accessibilityLabel("Pairing QR code")
            } else {
                MaxTheme.text(
                    "Max returned an address that cannot be used for pairing.",
                    style: .body,
                    color: .destructive
                )
            }
        }
        .padding(16)
        .background(Color.white)
        .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.card))
    }

    /// The QR code as a crisp bitmap: CoreImage generates it, nearest
    /// neighbor scaling keeps the modules square at 240 pt.
    private func qrImage(payload: String) -> NSImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(payload.utf8)
        filter.correctionLevel = "M"
        guard let output = filter.outputImage else { return nil }
        let scaled = output.transformed(by: CGAffineTransform(scaleX: 10, y: 10))
        let representation = NSCIImageRep(ciImage: scaled)
        let image = NSImage(size: representation.size)
        image.addRepresentation(representation)
        return image
    }
}
