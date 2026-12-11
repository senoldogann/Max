import Foundation
import ImageIO
import SwiftUI

/// The age of a frame as a short caption, for example "3s ago", in the given locale.
public func liveFrameAgeText(captureDate: Date, now: Date, locale: Locale) -> String {
    let seconds = max(0, Int(now.timeIntervalSince(captureDate)))
    if seconds == 0 {
        return String(localized: LocalizedStringResource("just now", locale: locale, bundle: .module))
    }
    return String(localized: LocalizedStringResource("\(seconds)s ago", locale: locale, bundle: .module))
}

/// Decodes a JPEG payload into a `CGImage` off the main actor. Returns nil
/// when the payload is not a decodable image.
private func decodeJPEG(_ data: Data) -> CGImage? {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil) else {
        return nil
    }
    return CGImageSourceCreateImageAtIndex(source, 0, nil)
}

/// The live browser view: subscribes to maxd's live stream and shows the
/// newest JPEG frame, scaled to fit.
///
/// Frames that arrive while one is decoding are dropped, so a slow decode
/// never queues up behind the stream. Capture runs only while this view is
/// on screen: appearing starts the stream, disappearing stops it.
@MainActor
@Observable
public final class LiveViewModel: Identifiable {
    public private(set) var latestFrameImage: CGImage?
    public private(set) var latestFrame: LiveFrame?
    public private(set) var errorMessage: String?
    /// The stream state folded from live events; the view renders its display.
    public private(set) var browserState = LiveBrowserStreamState()

    private let client: LiveClient
    private let baseURL: URL
    private let token: String
    private let maxWidth: Int
    private let maxHeight: Int
    private var streamTask: Task<Void, Never>?
    private var decoding = false

    public init(
        client: LiveClient,
        baseURL: URL,
        token: String,
        maxWidth: Int,
        maxHeight: Int
    ) {
        self.client = client
        self.baseURL = baseURL
        self.token = token
        self.maxWidth = maxWidth
        self.maxHeight = maxHeight
    }

    /// Starts the live stream. A no-op when already running.
    public func start() async {
        guard streamTask == nil else { return }
        errorMessage = nil
        streamTask = Task {
            do {
                for try await event in client.connect(
                    baseURL: baseURL,
                    token: token,
                    stream: .browser,
                    maxWidth: maxWidth,
                    maxHeight: maxHeight
                ) {
                    handle(event)
                }
            } catch is CancellationError {
                // Stopped: not an error.
            } catch {
                errorMessage = error.localizedDescription
            }
            streamTask = nil
        }
    }

    /// Stops the stream and tells maxd to stop watching.
    public func stop() async {
        streamTask?.cancel()
        streamTask = nil
        do {
            try await client.stop()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func handle(_ event: LiveStreamEvent) {
        browserState.apply(event)
        guard case .frame(let frame) = event, frame.frameType == .jpeg, !decoding else { return }
        decoding = true
        let payload = frame.payload
        Task {
            let image = await Task.detached { decodeJPEG(payload) }.value
            self.latestFrameImage = image
            self.latestFrame = frame
            self.decoding = false
        }
    }
}

/// Shows the newest live browser frame, or why there is none.
public struct LiveBrowserView: View {
    @Bindable private var model: LiveViewModel

    public init(model: LiveViewModel) {
        self.model = model
    }

    public var body: some View {
        Group {
            if let image = model.latestFrameImage, let frame = model.latestFrame,
                model.browserState.display == .live
            {
                VStack(alignment: .leading, spacing: 8) {
                    Image(image, scale: 1, label: Text("Browser", bundle: .module))
                        .resizable()
                        .scaledToFit()
                        .clipShape(RoundedRectangle(cornerRadius: MaxTheme.Radius.imageCard))
                    caption(frame: frame)
                }
            } else if let error = model.errorMessage {
                MaxTheme.verbatim(error, style: .caption, color: .destructive)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if model.browserState.display == .idle {
                idleState
            } else {
                MaxTheme.text(localized("Waiting for the browser…"), style: .caption)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .task { await model.start() }
        .onDisappear { Task { await model.stop() } }
    }

    /// The idle state: an icon and one line, and no Live caption. The
    /// frame is empty on purpose: a blank page is not a live picture.
    private var idleState: some View {
        VStack(spacing: 12) {
            MaxIcon.globe.image
                .resizable()
                .scaledToFit()
                .frame(width: MaxIcon.renderedSize, height: MaxIcon.renderedSize)
                .foregroundStyle(MaxTheme.ColorToken.link.color)
                .frame(
                    width: MaxTheme.Spacing.leadingAvatarSize,
                    height: MaxTheme.Spacing.leadingAvatarSize
                )
                .background(MaxTheme.ColorToken.link.color.opacity(0.15), in: Circle())
                .accessibilityHidden(true)
            MaxTheme.text(
                localized("Max is not using the browser right now"), style: .body
            )
            .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .accessibilityElement(children: .combine)
    }

    private func caption(frame: LiveFrame) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            HStack(spacing: 6) {
                Circle()
                    .fill(MaxTheme.ColorToken.statusGreen.color)
                    .frame(width: 8, height: 8)
                MaxTheme.text(localized("Live"), style: .caption)
                MaxTheme.verbatim(liveFrameAgeText(captureDate: frame.captureDate, now: context.date, locale: .current), style: .caption)
            }
        }
    }
}
