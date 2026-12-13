import CoreGraphics

/// Where the avatar draws its clip frame, relative to the avatar's own square.
///
/// The clips and the still are transparent 720 px squares with the elf resting low in the
/// middle and room around it for jumps, rings and sparkles. The avatar keeps its layout square
/// (`size`) and draws the clip frame larger than it, shifted so the resting elf fills the share
/// of the square it asks for; everything outside the square draws over the surroundings
/// instead of being cut, so a jump is never clipped.
public struct AvatarClipFrame: Equatable, Sendable {
    /// The side of the square the clip and still are drawn in, in points.
    public let side: CGFloat
    /// How far that square's center sits from the avatar square's center, in points.
    public let offset: CGSize
}

/// The geometry of the clip frame, from `docs/avatar-motion.md`.
public enum AvatarFraming {
    /// The side of every clip and of the still, in pixels.
    public static let clipSide: CGFloat = 720

    /// The resting elf's bounds in the clip frame (the first and last frame of every clip).
    public static let restingElf = CGRect(x: 224, y: 259, width: 271, height: 298)

    /// The resting elf's height as a share of the avatar square: bare, and inside a disc.
    public static let bareElfShare: CGFloat = 0.8
    public static let discElfShare: CGFloat = 0.6

    /// The clip frame that shows the resting elf `elfShare` of `size` tall, centered in the
    /// avatar square.
    public static func clipFrame(size: CGFloat, elfShare: CGFloat) -> AvatarClipFrame {
        let side = size * elfShare * clipSide / restingElf.height
        let scale = side / clipSide
        let center = clipSide / 2
        return AvatarClipFrame(
            side: side,
            offset: CGSize(
                width: (center - restingElf.midX) * scale,
                height: (center - restingElf.midY) * scale
            )
        )
    }
}
