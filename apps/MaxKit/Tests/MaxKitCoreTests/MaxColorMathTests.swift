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

    /// Secondary text on a custom bubble keeps 4.5:1 as drawn (task 920,
    /// dot's review of #1069): on `#767676` the quote's 0.85 over its 0.08
    /// inset and the location chip's 0.75 both blend under 3.7:1, so the
    /// dimming gives way until the blend clears 4.5:1, and stands if it does.
    func testSecondaryInkOnACustomBubbleKeepsContrast() {
        let grey = "#767676"
        let greyText = MaxContrast.readableTextHex(onBubbleHex: grey)
        XCTAssertLessThan(
            MaxContrast.blendedRatio(
                textHex: greyText, bubbleHex: grey, opacity: 0.85, insetOpacity: 0.08
            ), 4.5
        )
        XCTAssertLessThan(
            MaxContrast.blendedRatio(textHex: greyText, bubbleHex: grey, opacity: 0.75), 4.5
        )
        // Full-strength ink still misses on the quote's inset plate there,
        // so the plate goes too.
        XCTAssertEqual(
            MaxContrast.secondaryInk(
                textHex: greyText, bubbleHex: grey, requestedOpacity: 0.85, insetOpacity: 0.08
            ),
            MaxContrast.SecondaryInk(textOpacity: 1, insetOpacity: 0)
        )
        for bubble in ["#767676", "#808080", "#1D5FD6", "#B45309", "#FFFF00", "#12AB34"] {
            let text = MaxContrast.readableTextHex(onBubbleHex: bubble)
            for (requested, inset) in [(0.85, 0.08), (0.75, 0.0)] {
                let ink = MaxContrast.secondaryInk(
                    textHex: text, bubbleHex: bubble,
                    requestedOpacity: requested, insetOpacity: inset
                )
                XCTAssertGreaterThanOrEqual(
                    MaxContrast.blendedRatio(
                        textHex: text, bubbleHex: bubble,
                        opacity: ink.textOpacity, insetOpacity: ink.insetOpacity
                    ), 4.5, "\(bubble) at \(requested)/\(inset)"
                )
            }
        }
        // Dimming that already clears 4.5:1 is kept, inset and all.
        XCTAssertEqual(
            MaxContrast.secondaryInk(
                textHex: "#000000", bubbleHex: "#FFFF00",
                requestedOpacity: 0.85, insetOpacity: 0.08
            ),
            MaxContrast.SecondaryInk(textOpacity: 0.85, insetOpacity: 0.08)
        )
    }

    /// Edge colors that pass unrounded but miss 4.5:1 as drawn (task 932,
    /// dot's review of #1098): white at 0.85 over its 0.08 inset on
    /// `#0048F6` blends to 4.50197:1, drawn 4.49479:1, and at 0.75 on
    /// `#0048E4` to 4.50411:1, drawn 4.49290:1. Both must fall back to
    /// stronger ink and clear 4.5:1 after 8-bit rounding.
    func testSecondaryInkRoundsBlendsToDrawnChannels() {
        let cases: [(String, Double, Double, MaxContrast.SecondaryInk)] = [
            ("#0048F6", 0.85, 0.08, MaxContrast.SecondaryInk(textOpacity: 1, insetOpacity: 0.08)),
            ("#0048E4", 0.75, 0, MaxContrast.SecondaryInk(textOpacity: 1, insetOpacity: 0)),
        ]
        for (bubble, requested, inset, expected) in cases {
            let text = MaxContrast.readableTextHex(onBubbleHex: bubble)
            XCTAssertLessThan(
                MaxContrast.blendedRatio(
                    textHex: text, bubbleHex: bubble, opacity: requested, insetOpacity: inset
                ), 4.5, "\(bubble) at \(requested)/\(inset)"
            )
            let ink = MaxContrast.secondaryInk(
                textHex: text, bubbleHex: bubble,
                requestedOpacity: requested, insetOpacity: inset
            )
            XCTAssertEqual(ink, expected, "\(bubble) at \(requested)/\(inset)")
            XCTAssertGreaterThanOrEqual(
                MaxContrast.blendedRatio(
                    textHex: text, bubbleHex: bubble,
                    opacity: ink.textOpacity, insetOpacity: ink.insetOpacity
                ), 4.5, "\(bubble) at \(requested)/\(inset)"
            )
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
