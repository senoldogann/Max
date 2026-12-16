import MaxKitCore
import XCTest

/// The pure color math behind the custom bubble color (task 906): the
/// text color that follows any picked bubble color, and the canonical
/// hex a pick is stored as.
final class MaxColorMathTests: XCTestCase {

    /// Dark bubbles take white text, light ones black — including the
    /// awkward middle: pure yellow and mid-grey both take black,
    /// because white on them falls under 4.5:1.
    func testReadableTextFollowsTheBubbleColor() {
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#000000"), "#FFFFFF")
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#1D5FD6"), "#FFFFFF")
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#FFFFFF"), "#000000")
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#FFFF00"), "#000000")
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#808080"), "#000000")
        XCTAssertEqual(MaxContrast.readableTextHex(onBubbleHex: "#767676"), "#000000")
    }

    /// Whatever the owner picks, the chosen text clears 4.5:1: swept
    /// over a coarse RGB cube, the worst color still passes.
    func testReadableTextAlwaysClearsContrast() {
        for red in stride(from: 0, through: 255, by: 17) {
            for green in stride(from: 0, through: 255, by: 17) {
                for blue in stride(from: 0, through: 255, by: 17) {
                    let bubble = MaxHex.string(
                        red: Double(red) / 255,
                        green: Double(green) / 255,
                        blue: Double(blue) / 255
                    )
                    let text = MaxContrast.readableTextHex(onBubbleHex: bubble)
                    XCTAssertGreaterThanOrEqual(
                        MaxContrast.ratio(text, bubble), 4.5, "\(text) on \(bubble)"
                    )
                }
            }
        }
    }

    /// A stored pick is canonical `#RRGGBB`; anything else is dropped
    /// rather than drawn as black.
    func testNormalizedHex() {
        XCTAssertEqual(MaxHex.normalized("#1d5fd6"), "#1D5FD6")
        XCTAssertEqual(MaxHex.normalized("FFFF00"), "#FFFF00")
        XCTAssertNil(MaxHex.normalized("#FFF"))
        XCTAssertNil(MaxHex.normalized("#GGGGGG"))
        XCTAssertNil(MaxHex.normalized(""))
        XCTAssertNil(MaxHex.normalized("#1234567"))
    }

    /// Channels format back to the hex they came from, clamped.
    func testHexStringRoundTrip() {
        XCTAssertEqual(MaxHex.string(red: 1, green: 1, blue: 0), "#FFFF00")
        XCTAssertEqual(MaxHex.string(red: 0, green: 0, blue: 0), "#000000")
        XCTAssertEqual(MaxHex.string(red: 2, green: -1, blue: 0.5), "#FF0080")
        let rgb = MaxHex.components("#2F6FDE")
        XCTAssertEqual(
            MaxHex.string(red: rgb.red, green: rgb.green, blue: rgb.blue), "#2F6FDE"
        )
    }
}
