import UIKit

extension Notification.Name {
    /// A shake asked for the problem report. The object is the
    /// screenshot JPEG captured from the shaken window, or nil when
    /// the capture produced no image.
    static let maxShakeToReport = Notification.Name(
        "dev.senoldogan.max.shakeToReport"
    )
}

extension UIWindow {
    /// A shake opens the problem report, with a screenshot of this
    /// window taken before the sheet covers it. The Settings toggle
    /// is read first, so a shake with the toggle off captures
    /// nothing. The root receives the notification and decides
    /// whether the sheet can open now.
    open override func motionEnded(
        _ motion: UIEvent.EventSubtype, with event: UIEvent?
    ) {
        super.motionEnded(motion, with: event)
        guard motion == .motionShake,
            UserDefaults.standard.object(
                forKey: IOSReportCenter.shakeEnabledKey
            ) as? Bool ?? true
        else {
            return
        }
        NotificationCenter.default.post(
            name: .maxShakeToReport, object: captureJPEG()
        )
    }

    /// This window as a JPEG at 0.7 quality, drawn as it stands
    /// without waiting for another layout pass.
    func captureJPEG() -> Data? {
        let renderer = UIGraphicsImageRenderer(bounds: bounds)
        let image = renderer.image { _ in
            drawHierarchy(in: bounds, afterScreenUpdates: false)
        }
        return image.jpegData(compressionQuality: 0.7)
    }

    /// The key window's screenshot, for the Settings row that opens
    /// the same sheet a shake does.
    static func keyWindowJPEG() -> Data? {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .flatMap(\.windows)
            .first(where: \.isKeyWindow)?
            .captureJPEG()
    }
}
