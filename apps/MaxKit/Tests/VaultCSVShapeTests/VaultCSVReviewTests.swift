import XCTest
@testable import VaultCSVShape

/// Task 312: structural CSV review from synthetic inputs only.
final class VaultCSVReviewTests: XCTestCase {
    private func review(_ bytes: [UInt8], as layout: VaultCSVShape.Layout) -> VaultCSVShape.Review {
        VaultCSVShape.review(bytes, as: layout)
    }

    private let basic = "name,url,username,password"
    private let row = "alpha,example.test,member,placeholder"

    func testSelectedShapeIsRequiredAndOnlyTheCountComesBack() {
        let headers: [(VaultCSVShape.Layout, String, Int)] = [
            (.basic, basic, 4),
            (.annotated, basic + ",note", 5),
            (.titled, "Title,URL,Username,Password,Notes,OTPAuth", 6),
            (.dated, "url,username,password,httpRealm,formActionOrigin,guid,"
                + "timeCreated,timeLastUsed,timePasswordChanged", 9),
            (.typed, "folder,favorite,type,name,notes,fields,reprompt,"
                + "login_uri,login_username,login_password,login_totp", 11),
            (.tagged, "Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes", 9)
        ]
        for (expected, header, width) in headers {
            let line = Array(repeating: "item", count: width).joined(separator: ",")
            let bytes = Array((header + "\n" + line + "\n" + line).utf8)
            for selected in VaultCSVShape.Layout.allCases {
                XCTAssertEqual(review(bytes, as: selected), selected == expected ? .rows(2) : .reject)
            }
        }
    }

    func testBOMQuotesLineEndingsAndEmptyFinalColumn() {
        let csv = "\u{FEFF}\"name\",url,\"username\",password\r\n"
            + "\"a,b\",\"x\"\"y\",\"line\r\nbreak\",one\r\n"
            + "ö,二,\"line\nbreak\",\n"
        XCTAssertEqual(review(Array(csv.utf8), as: .basic), .rows(2))
    }

    func testNoGuessingOrPartialReview() {
        XCTAssertEqual(review([], as: .basic), .reject)
        XCTAssertEqual(review(Array((basic + "\n").utf8), as: .basic), .reject)
        for header in ["", basic + ",extra", "name,url,username,username",
                       "url,name,username,password", " name,url,username,password",
                       "name,url,userName,password", "\"name\"x,url,username,password"] {
            let input = header + "\n" + row
            XCTAssertEqual(review(Array(input.utf8), as: .basic), .reject)
        }
        let prefix = Array((basic + "\n" + row + "\n").utf8)
        for bad in ["\n", "a,b,c", "a,b,c,d,e", "\"a,b,c,d", "a,\"b\"x,c,d",
                    "a,b,c,d\"", "a,b,c,\0", "a,b,c,d\r", "a,b,c,\"d\re\""] {
            XCTAssertEqual(review(prefix + bad.utf8, as: .basic), .reject)
        }
        XCTAssertEqual(review(prefix + "a,b,c,".utf8 + [0xFF], as: .basic), .reject)
    }

    func testRecordAndFieldLimitsAreInclusive() {
        let records = basic + String(repeating: "\n" + row, count: 1_000)
        XCTAssertEqual(review(Array(records.utf8), as: .basic), .rows(1_000))
        XCTAssertEqual(review(Array((records + "\n" + row).utf8), as: .basic), .reject)
        let field = basic + "\na,b,c," + String(repeating: "x", count: 16_384)
        XCTAssertEqual(review(Array(field.utf8), as: .basic), .rows(1))
        XCTAssertEqual(review(Array((field + "x").utf8), as: .basic), .reject)
    }

    func testWireByteLimitIncludesQuotesAndMultibyteScalars() {
        let start = basic + "\na,b,c,\"" + String(repeating: "ø", count: 8_191)
        XCTAssertEqual(review(Array((start + "\"").utf8), as: .basic), .rows(1))
        XCTAssertEqual(review(Array((start + "x\"").utf8), as: .basic), .reject)
    }

    func testTotalInputBoundCountsDelimitersToo() {
        let block = "\na,b,c," + String(repeating: "x", count: 16_377)
        let bytes = Array((basic + String(repeating: block, count: 64)).utf8)
        let exact = Array(bytes.prefix(1_048_576))
        XCTAssertEqual(review(exact, as: .basic), .rows(64))
        XCTAssertEqual(review(exact + [10], as: .basic), .reject)
    }
}
