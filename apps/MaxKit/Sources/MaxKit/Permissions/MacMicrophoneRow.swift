#if os(macOS)
    import AppKit
    import AVFoundation
    import SwiftUI

    /// The Mac's own microphone grant, beside the MaxAgent grants in
    /// setup and in Settings → Permissions (task 870). Dictation runs in
    /// this app, so the grant is this app's: the row reads
    /// `AVCaptureDevice` directly and never asks the engine. While macOS
    /// has not asked, Allow raises the system prompt here; once refused,
    /// the Microphone pane is the way back.
    public struct MacMicrophonePermissionRow: View {
        @Environment(\.openURL) private var openURL
        @State private var status = AVCaptureDevice.authorizationStatus(for: .audio)
        @State private var isAsking = false

        public init() {}

        public var body: some View {
            HStack(spacing: 10) {
                MaxIcon.microphone.view(size: MaxTheme.Spacing.smallIconSize)
                    .foregroundStyle(MaxTheme.ColorToken.textSecondary.color)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    MaxTheme.verbatim(PermissionPane.microphone.label, style: .body)
                    MaxTheme.verbatim(permissionDetail(for: .microphone), style: .caption)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 12)
                PermissionStatusLabel(presentation: permissionStatusPresentation(for: state))
                control
            }
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("permission-row-microphone")
            .onReceive(
                NotificationCenter.default.publisher(
                    for: NSApplication.didBecomeActiveNotification
                )
            ) { _ in
                // The owner may have flipped the switch in System Settings.
                status = AVCaptureDevice.authorizationStatus(for: .audio)
            }
        }

        private var state: PermissionState {
            switch status {
            case .authorized: return .granted
            case .notDetermined: return .notAsked
            case .denied, .restricted: return .denied
            @unknown default: return .unknown("microphone")
            }
        }

        private var buttonTitle: String {
            status == .notDetermined
                ? String(localized: "Allow…", table: "Permissions", bundle: .module)
                : String(
                    localized: "Open System Settings", table: "PermissionPolicy",
                    bundle: .module
                )
        }

        private var buttonLabel: String {
            let key: String.LocalizationValue =
                status == .notDetermined ? "Allow %@ access" : "Open System Settings for %@"
            let table = status == .notDetermined ? "Permissions" : "PermissionPolicy"
            return String(
                format: String(localized: key, table: table, bundle: .module),
                PermissionPane.microphone.label
            )
        }

        @ViewBuilder
        private var control: some View {
            if isAsking {
                ProgressView().controlSize(.small)
                    .accessibilityLabel(buttonLabel)
            } else if status != .authorized {
                Button(buttonTitle) {
                    if status == .notDetermined {
                        isAsking = true
                        Task {
                            _ = await AVCaptureDevice.requestAccess(for: .audio)
                            status = AVCaptureDevice.authorizationStatus(for: .audio)
                            isAsking = false
                        }
                    } else if let url = PermissionPane.microphone.settingsURL {
                        openURL(url)
                    }
                }
                .buttonStyle(.bordered)
                .maxPointerCursor()
                .controlSize(.small)
                .accessibilityLabel(buttonLabel)
                .accessibilityIdentifier("permission-row-microphone-grant")
            }
        }
    }
#endif
