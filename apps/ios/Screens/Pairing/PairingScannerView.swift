import AVFoundation
import MaxKit
import SwiftUI
import VisionKit
import os

private let pairingCameraLogger = Logger(subsystem: "dev.senoldogan.max", category: "Pairing")

/// Whether the pairing scanner may open, from the camera permission.
enum PairingCameraAccess: Equatable {
    case granted
    /// Not asked yet: the system prompt comes first.
    case undetermined
    /// Turned off or restricted: only Settings can change it.
    case denied

    /// The access for a camera authorization status, as a pure mapping.
    static func from(_ status: AVAuthorizationStatus) -> PairingCameraAccess {
        switch status {
        case .authorized: return .granted
        case .notDetermined: return .undetermined
        default: return .denied
        }
    }

    /// The access now, asking for it when it was never asked.
    static func request() async -> PairingCameraAccess {
        switch from(AVCaptureDevice.authorizationStatus(for: .video)) {
        case .granted: return .granted
        case .denied: return .denied
        case .undetermined:
            return await AVCaptureDevice.requestAccess(for: .video) ? .granted : .denied
        }
    }
}

/// In place of the scan button while the camera is off for Max: why the
/// scanner cannot open, and the way to Max's page in Settings.
struct PairingCameraDeniedView: View {
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(spacing: 8) {
            MaxTheme.text(
                "Allow camera access in Settings to scan the code on your Mac.",
                style: .rowSubtitle
            )
            .multilineTextAlignment(.center)
            Button {
                guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
                openURL(url)
            } label: {
                MaxTheme.text("Open Settings", style: .body)
                    .padding(.horizontal, MaxTheme.Spacing.screenMargin)
                    .padding(.vertical, 10)
                    .background(MaxTheme.ColorToken.surfaceMuted.color, in: Capsule())
                    .contentShape(Capsule())
            }
            .buttonStyle(.plain)
        }
    }
}

/// The camera scanner for the Mac's pairing QR code, QR only. The first
/// recognized payload is handed back; validation happens in the pairing
/// screen, so a foreign QR code never triggers a request.
struct PairingScannerView: UIViewControllerRepresentable {

    let onPayload: (String) -> Void
    /// The camera would not start, as when access was turned off while
    /// the sheet opened: the screen then says how to allow it.
    let onUnavailable: () -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onPayload: onPayload)
    }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(
            recognizedDataTypes: [.barcode(symbologies: [.qr])],
            qualityLevel: .balanced,
            recognizesMultipleItems: false,
            isHighFrameRateTrackingEnabled: false,
            isPinchToZoomEnabled: true,
            isGuidanceEnabled: true,
            isHighlightingEnabled: true
        )
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(
        _ scanner: DataScannerViewController, context: Context
    ) {
        guard !scanner.isScanning, !context.coordinator.didReport else { return }
        do {
            try scanner.startScanning()
        } catch {
            pairingCameraLogger.warning(
                "the pairing scanner did not start: \(error.localizedDescription, privacy: .public)"
            )
            // Not during this view update: the handler changes the screen's state.
            Task { @MainActor in onUnavailable() }
        }
    }

    static func dismantleUIViewController(
        _ scanner: DataScannerViewController, coordinator: Coordinator
    ) {
        scanner.stopScanning()
    }

    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private let onPayload: (String) -> Void
        /// A payload went back; the scanner stays stopped after it.
        private(set) var didReport = false

        init(onPayload: @escaping (String) -> Void) {
            self.onPayload = onPayload
        }

        func dataScanner(
            _ dataScanner: DataScannerViewController,
            didAdd addedItems: [RecognizedItem],
            allItems: [RecognizedItem]
        ) {
            guard !didReport else { return }
            for item in addedItems {
                if case .barcode(let barcode) = item,
                    let payload = barcode.payloadStringValue
                {
                    didReport = true
                    dataScanner.stopScanning()
                    onPayload(payload)
                    return
                }
            }
        }
    }
}
