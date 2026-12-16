import SwiftUI

/// One feed item's trailing thumbnail (task 909), shared by the iPhone and
/// Mac rows. The engine stores the chosen source picture as media; this
/// loads it through the session's card image loader, never hotlinks the
/// source page, and keeps its box fixed from the first frame. A row without
/// a picture keeps its existing glyph and draws no thumbnail.
public struct FeedPicture: View {
    let imageID: String
    let session: FeedSession

    public init(imageID: String, session: FeedSession) {
        self.imageID = imageID
        self.session = session
    }

    @State private var slot = CardPictureSlot<CGImage>()

    private var loadKey: String {
        "\(imageID)|\(session.cardImages.isAvailable)"
    }

    public var body: some View {
        Rectangle()
            .fill(
                slot.load(for: loadKey) == .unavailable
                    ? Color.clear
                    : MaxTheme.ColorToken.surfaceMuted.color
            )
            .overlay { drawn }
            .clipped()
            .task(id: loadKey) { await fetch() }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(localized("Feed picture", table: "Feed")))
            .accessibilityIdentifier("feed-row-picture")
    }

    @ViewBuilder private var drawn: some View {
        if let picture = slot.picture(for: loadKey) {
            Image(decorative: picture, scale: 1)
                .resizable()
                .scaledToFill()
        }
    }

    private func fetch() async {
        guard !Task.isCancelled else { return }
        let key = loadKey
        slot.begin(key: key)
        guard session.cardImages.isAvailable else {
            slot.markUnavailable(key: key)
            return
        }
        let found = await session.cardImages.picture(id: imageID)
        guard !Task.isCancelled else { return }
        slot.publish(
            found,
            load: found.map { .loaded(width: $0.width, height: $0.height) } ?? .unavailable,
            for: key
        )
    }
}
