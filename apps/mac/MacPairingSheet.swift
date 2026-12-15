import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins
import MaxKit
import SwiftUI

/// The pairing sheet: a QR code of the one-time code, its countdown, and a
/// button for a fresh code. While it is open it reloads the device list
/// every five seconds, so a phone the owner just paired appears behind it;
/// the confirmation itself is `PairingNotifier`'s app-wide alert.
///
/// Without the Mac's Tailscale address in Settings → Engine there is no
/// address a phone could reach, so the sheet names the two steps (install
/// Tailscale, then enter the address) and offers each, instead of showing a
/// code that cannot work.
struct MacPairingSheet: View {
    let session: DevicesSession
    /// Opens Settings → Engine, where the iPhone address is entered.
    let showEngineSettings: () -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL

    /// Tailscale's download page for the Mac.
    private static let tailscaleDownload = URL(string: "https://tailscale.com/download/mac")

    var body: some View {
        VStack(spacing: 16) {
            MaxTheme.text("Pair an iPhone", style: .sheetTitle)
            TimelineView(.periodic(from: .now, by: 1)) { context in
                content(now: context.date)
            }
            HStack {
                Button("New code") {
                    Task { await session.createPairingCode() }
                }
                .disabled(session.isCreatingCode || (session.pairingCode != nil && session.pairingCode?.url == nil))
                Spacer()
                Button("Done") {
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .accessibilityIdentifier("pairing-sheet-done")
            }
        }
        .padding(24)
        .frame(width: 360)
        .task {
            await session.createPairingCode()
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(5))
                guard !Task.isCancelled else { break }
                await session.load()
            }
        }
    }

    @ViewBuilder
    private func content(now: Date) -> some View {
        if let code = session.pairingCode {
            if let url = code.url {
                if pairingCodeIsExpired(code, now: now) {
                    countdown(code, now: now)
                } else if let payload = pairingURL(url: url, code: code.code), let image = qrImage(payload: payload) {
                    qrCode(image)
                    MaxTheme.text("Open Max on your iPhone and scan this code.", style: .rowSubtitle)
                        .multilineTextAlignment(.center)
                    countdown(code, now: now)
                } else {
                    MaxTheme.text(
                        "Max returned an address that cannot be used for pairing.",
                        style: .rowSubtitle
                    )
                    .multilineTextAlignment(.center)
                }
            } else {
                noTailscale
            }
        } else if session.isCreatingCode {
            ProgressView().accessibilityLabel("Creating a pairing code")
        } else if let errorText = session.pairingCodeError {
            MaxTheme.verbatim(errorText, style: .rowSubtitle)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// What is missing, and where to get it.
    private var noTailscale: some View {
        VStack(spacing: 12) {
            MaxTheme.text(
                "Pairing needs your Mac’s Tailscale address. Install Tailscale if you have not, then enter the address in Settings → Engine.",
                style: .rowSubtitle
            )
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("pairing-needs-tailscale")
            HStack(spacing: 12) {
                if let url = Self.tailscaleDownload {
                    Button("Get Tailscale") {
                        openURL(url)
                    }
                }
                Button("Open engine settings") {
                    dismiss()
                    showEngineSettings()
                }
                .accessibilityIdentifier("pairing-open-engine-settings")
            }
        }
    }

    private func countdown(_ code: PairingCode, now: Date) -> some View {
        MaxTheme.verbatim(
            pairingCountdownText(
                expiresAt: pairingCodeExpiryDate(code) ?? now, now: now, locale: .current
            ),
            style: .caption,
            color: pairingCodeIsExpired(code, now: now) ? .textPrimary : .textSecondary
        )
    }

    private func qrCode(_ image: NSImage) -> some View {
        Image(nsImage: image)
            .interpolation(.none)
            .resizable()
            .frame(width: 240, height: 240)
            .accessibilityLabel("Pairing QR code")
            .padding(16)
            // A QR code needs a light quiet zone in both appearances.
            .background(MaxTheme.ColorToken.cardText.color)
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
