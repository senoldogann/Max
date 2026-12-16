#if os(macOS)
import CoreGraphics
import Foundation
import ImageIO
@preconcurrency import ScreenCaptureKit
import UniformTypeIdentifiers

/// Fixed reasons: titles, window names and native error descriptions never escape.
public enum WindowSnapshotError: Error, Equatable, Sendable {
    case busy
    case cancelled
    case invalidSelection
    case protectedWindow
    case captureFailed
    case imageTooLarge
}

struct WindowSnapshotPixels: Equatable {
    static let maxEdge = 1600
    static let maxBytes = 4 * 1024 * 1024

    let width: Int
    let height: Int

    init(points: CGSize, scale: CGFloat) throws {
        let w = points.width * scale
        let h = points.height * scale
        guard scale.isFinite, scale >= 1, scale <= 4,
              w.isFinite, h.isFinite, w >= 2, h >= 2
        else { throw WindowSnapshotError.invalidSelection }
        let shrink = min(1, CGFloat(Self.maxEdge) / max(w, h))
        width = max(1, Int((w * shrink).rounded(.down)))
        height = max(1, Int((h * shrink).rounded(.down)))
    }
}

enum WindowSnapshotSelection {
    static let excludedBundles = [
        "dev.senoldogan.max", "dev.senoldogan.max.agent", "com.apple.Passwords",
        "com.apple.keychainaccess", "com.apple.SecurityAgent", "com.apple.loginwindow",
        "com.apple.LocalAuthentication.UIAgent", "com.1password.1password",
        "com.agilebits.onepassword7", "com.bitwarden.desktop"
    ]

    static func validate(
        isWindowFilter: Bool, windowCount: Int, id: CGWindowID?, pid: pid_t?,
        bundle: String?, layer: Int?, isOnScreen: Bool, ownBundle: String?
    ) throws {
        guard isWindowFilter, windowCount == 1, let id, id != 0,
              let pid, pid > 0, let bundle, !bundle.isEmpty, layer == 0, isOnScreen
        else { throw WindowSnapshotError.invalidSelection }
        let denied = excludedBundles + [ownBundle].compactMap { $0 }
        guard !denied.contains(where: { $0.caseInsensitiveCompare(bundle) == .orderedSame })
        else { throw WindowSnapshotError.protectedWindow }
    }
}

/// A dormant app-only adapter. The caller must be an explicit owner action.
/// No composer, daemon, picker hotkey, or model path calls it yet.
@MainActor
public final class MacWindowSnapshotCapture {
    public static let shared = MacWindowSnapshotCapture()

    private var active: Request?

    private init() {}

    public func capture() async throws -> Data {
        let id = UUID()
        let jpeg: Data = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                present(id: id, continuation: continuation)
            }
        } onCancel: { [weak self] in
            Task { @MainActor in
                self?.finish(id: id, with: .failure(.cancelled))
            }
        }
        guard !Task.isCancelled else { throw WindowSnapshotError.cancelled }
        return jpeg
    }

    private func present(id: UUID, continuation: CheckedContinuation<Data, any Error>) {
        guard !Task.isCancelled else {
            continuation.resume(throwing: WindowSnapshotError.cancelled)
            return
        }
        let picker = SCContentSharingPicker.shared
        guard active == nil, !picker.isActive else {
            continuation.resume(throwing: WindowSnapshotError.busy)
            return
        }
        let observer = SnapshotPickerObserver(id: id, owner: self)
        active = Request(id: id, observer: observer, configuration: picker.defaultConfiguration,
                         continuation: continuation)
        var configuration = SCContentSharingPickerConfiguration()
        configuration.allowedPickerModes = [.singleWindow]
        configuration.allowsChangingSelectedContent = false
        configuration.excludedBundleIDs = WindowSnapshotSelection.excludedBundles
            + [Bundle.main.bundleIdentifier].compactMap { $0 }
        picker.defaultConfiguration = configuration
        picker.add(observer)
        picker.isActive = true
        picker.present(using: .window)
    }

    fileprivate func selected(id: UUID, filter: SCContentFilter) {
        guard let request = active, request.id == id, request.capture == nil else { return }
        request.capture = Task { [weak self] in
            let result = await Self.snapshot(filter)
            self?.finish(id: id, with: result)
        }
    }

    fileprivate func finish(id: UUID, with result: Result<Data, WindowSnapshotError>) {
        guard let request = active, request.id == id else { return }
        active = nil
        let picker = SCContentSharingPicker.shared
        picker.remove(request.observer)
        picker.isActive = false
        picker.defaultConfiguration = request.configuration
        switch result {
        case .success(let jpeg): request.continuation.resume(returning: jpeg)
        case .failure(let error):
            request.capture?.cancel()
            request.continuation.resume(throwing: error)
        }
    }

    private static func snapshot(_ filter: SCContentFilter) async -> Result<Data, WindowSnapshotError> {
        do {
            try Task.checkCancellation()
            let windows = filter.includedWindows
            let window = windows.first
            try WindowSnapshotSelection.validate(
                isWindowFilter: filter.style == .window, windowCount: windows.count,
                id: window?.windowID, pid: window?.owningApplication?.processID,
                bundle: window?.owningApplication?.bundleIdentifier, layer: window?.windowLayer,
                isOnScreen: window?.isOnScreen == true, ownBundle: Bundle.main.bundleIdentifier
            )
            let pixels = try WindowSnapshotPixels(
                points: filter.contentRect.size, scale: CGFloat(filter.pointPixelScale)
            )
            let configuration = SCStreamConfiguration()
            configuration.width = pixels.width
            configuration.height = pixels.height
            configuration.showsCursor = false
            configuration.capturesAudio = false
            configuration.ignoreShadowsSingleWindow = true
            // The picker filter is used as returned. No alternate capture target exists.
            let image = try await SCScreenshotManager.captureImage(
                contentFilter: filter, configuration: configuration
            )
            try Task.checkCancellation()
            let captured = CapturedPixels(image: image)
            let jpeg = try await Task.detached(priority: .userInitiated) {
                try Self.encodeJPEG(captured.image)
            }.value
            try Task.checkCancellation()
            return .success(jpeg)
        } catch is CancellationError {
            return .failure(.cancelled)
        } catch let error as WindowSnapshotError {
            return .failure(error)
        } catch {
            return .failure(.captureFailed)
        }
    }

    nonisolated static func encodeJPEG(_ image: CGImage) throws -> Data {
        guard image.width <= WindowSnapshotPixels.maxEdge,
              image.height <= WindowSnapshotPixels.maxEdge
        else { throw WindowSnapshotError.imageTooLarge }
        let bytes = NSMutableData()
        guard let target = CGImageDestinationCreateWithData(
            bytes as CFMutableData, UTType.jpeg.identifier as CFString, 1, nil
        ) else { throw WindowSnapshotError.captureFailed }
        CGImageDestinationAddImage(
            target, image, [kCGImageDestinationLossyCompressionQuality as String: 0.8] as CFDictionary
        )
        guard CGImageDestinationFinalize(target), bytes.length > 0
        else { throw WindowSnapshotError.captureFailed }
        guard bytes.length <= WindowSnapshotPixels.maxBytes
        else { throw WindowSnapshotError.imageTooLarge }
        return bytes as Data
    }

    @MainActor
    private final class Request {
        let id: UUID
        let observer: SnapshotPickerObserver
        let configuration: SCContentSharingPickerConfiguration
        let continuation: CheckedContinuation<Data, any Error>
        var capture: Task<Void, Never>?

        init(id: UUID, observer: SnapshotPickerObserver,
             configuration: SCContentSharingPickerConfiguration,
             continuation: CheckedContinuation<Data, any Error>) {
            self.id = id
            self.observer = observer
            self.configuration = configuration
            self.continuation = continuation
        }
    }
}

/// The captured CGImage is immutable. The worker only encodes these pixels.
private struct CapturedPixels: @unchecked Sendable {
    let image: CGImage
}

/// The system owns the selected filter; our immutable handoff only reads it on MainActor.
private struct PickerSelection: @unchecked Sendable {
    let filter: SCContentFilter
}

/// The observer belongs to one picker request. A late callback keeps the old id.
private final class SnapshotPickerObserver: NSObject, SCContentSharingPickerObserver {
    private let id: UUID
    private weak var owner: MacWindowSnapshotCapture?

    init(id: UUID, owner: MacWindowSnapshotCapture) {
        self.id = id
        self.owner = owner
    }

    func contentSharingPicker(
        _ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?
    ) {
        guard stream == nil else { return }
        let selection = PickerSelection(filter: filter)
        Task { @MainActor [weak owner, id] in
            owner?.selected(id: id, filter: selection.filter)
        }
    }

    func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        guard stream == nil else { return }
        Task { @MainActor [weak owner, id] in
            owner?.finish(id: id, with: .failure(.cancelled))
        }
    }

    func contentSharingPickerStartDidFailWithError(_ error: any Error) {
        Task { @MainActor [weak owner, id] in
            owner?.finish(id: id, with: .failure(.captureFailed))
        }
    }
}
#endif
