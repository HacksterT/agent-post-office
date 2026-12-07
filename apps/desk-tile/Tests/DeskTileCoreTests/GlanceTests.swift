import Foundation
import Testing

@testable import DeskTileCore

private func parse(_ text: String) -> Counts? {
    Counts.parse(Data(text.utf8))
}

@Suite struct ParsingTests {
    @Test func theGlanceObjectParsesToTheThreeCounts() {
        #expect(
            parse(#"{"in_line": 3, "flagged": 0, "to_sign": 12}"# + "\n")
                == Counts(inLine: 3, flagged: 0, toSign: 12))
        #expect(
            parse(#"{"to_sign":1,"in_line":0,"flagged":2}"#)
                == Counts(inLine: 0, flagged: 2, toSign: 1))
    }

    @Test(
        "Anything but the exact object is a failure",
        arguments: [
            #"{"in_line": 1, "flagged": 0}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "extra": 0}"#,
            #"{"in_line": -1, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": 1.5, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": 1.0, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": 1e2, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": 99999999999999999999, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": "1", "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": true, "flagged": 0, "to_sign": 0}"#,
            #"{"in_line": null, "flagged": 0, "to_sign": 0}"#,
            #"[1, 0, 0]"#,
            #"3"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0} {}"#,
            "",
            "\n",
            "not json",
        ])
    func rejected(_ text: String) {
        #expect(parse(text) == nil)
    }
}

@Suite struct OutcomeTests {
    private let good = Data(#"{"in_line": 1, "flagged": 2, "to_sign": 3}"#.utf8)
    private let noStore = Data("postoffice: no post office store at /tmp/x\n".utf8)

    @Test func exitZeroWithGoodJSONGivesTheCounts() {
        #expect(
            GlanceOutcome(exitStatus: 0, stdout: good, stderr: Data())
                == .counts(Counts(inLine: 1, flagged: 2, toSign: 3)))
    }

    @Test func exitZeroWithBadJSONIsAFailure() {
        #expect(GlanceOutcome(exitStatus: 0, stdout: Data("{}".utf8), stderr: Data()) == .failure)
    }

    @Test func exitOneWithTheNoStoreTextIsNoStore() {
        #expect(GlanceOutcome(exitStatus: 1, stdout: Data(), stderr: noStore) == .noStore)
    }

    @Test func exitOneWithOtherTextIsAFailure() {
        #expect(
            GlanceOutcome(exitStatus: 1, stdout: Data(), stderr: Data("postoffice: boom\n".utf8))
                == .failure)
        #expect(GlanceOutcome(exitStatus: 1, stdout: good, stderr: Data()) == .failure)
    }

    @Test func anyOtherExitIsAFailure() {
        #expect(GlanceOutcome(exitStatus: 2, stdout: good, stderr: noStore) == .failure)
    }
}

@Suite struct DisplayTests {
    @Test func allZeroIsAllClear() {
        let state = DisplayState(.counts(Counts(inLine: 0, flagged: 0, toSign: 0)))
        #expect(state == .allClear)
        #expect(state.status == "All clear")
    }

    @Test func anyCountShowsTheThreeRowsInOrderWithLightsOnNonzero() {
        let state = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        #expect(
            state
                == .rows([
                    DisplayRow(label: "In line", count: "3", lit: true),
                    DisplayRow(label: "Flagged", count: "0", lit: false),
                    DisplayRow(label: "To sign", count: "1", lit: true),
                ]))
        #expect(state.status == nil)
    }

    @Test func noStoreSaysNoPostOffice() {
        #expect(DisplayState(.noStore) == .noStore)
        #expect(DisplayState(.noStore).status == "No post office")
    }

    @Test func failureSaysItCantReadAndCarriesNoCounts() {
        let state = DisplayState(.failure)
        #expect(state == .failure)
        #expect(state.status == "Can't read the post office")
        if case .rows = state { Issue.record("a failure must not carry counts") }
    }

    @Test func formatting() {
        #expect(formatCount(0) == "0")
        #expect(formatCount(7) == "7")
        #expect(formatCount(99) == "99")
        #expect(formatCount(100) == "99+")
        #expect(formatCount(5000) == "99+")
        let state = DisplayState(.counts(Counts(inLine: 100, flagged: 99, toSign: 0)))
        guard case .rows(let rows) = state else {
            Issue.record("expected rows")
            return
        }
        #expect(rows.map(\.count) == ["99+", "99", "0"])
    }

    @Test func accessibilityTextReadsTheRowsInOrder() {
        let state = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        #expect(state.accessibilityText == "In line 3, Flagged 0, To sign 1")
    }

    @Test func accessibilityTextCapsCountsAsDrawn() {
        let state = DisplayState(.counts(Counts(inLine: 100, flagged: 99, toSign: 0)))
        #expect(state.accessibilityText == "In line 99+, Flagged 99, To sign 0")
    }

    @Test func accessibilityTextIsTheStatusOtherwise() {
        #expect(
            DisplayState(.counts(Counts(inLine: 0, flagged: 0, toSign: 0))).accessibilityText
                == "All clear")
        #expect(DisplayState(.noStore).accessibilityText == "No post office")
        #expect(DisplayState(.failure).accessibilityText == "Can't read the post office")
    }

    @Test func accessibilityValueAddsEachFooterToTheRows() {
        let state = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        #expect(
            DisplayState.accessibilityValue(
                state: state, footer: WindowSupervisor.State.stopped.footer)
                == "In line 3, Flagged 0, To sign 1. Window stopped")
        #expect(
            DisplayState.accessibilityValue(
                state: state, footer: WindowSupervisor.State.elsewhere.footer)
                == "In line 3, Flagged 0, To sign 1. Window running elsewhere")
    }

    @Test func accessibilityValueAddsEachFooterToTheStatus() {
        let stopped = WindowSupervisor.State.stopped.footer
        let elsewhere = WindowSupervisor.State.elsewhere.footer
        #expect(
            DisplayState.accessibilityValue(state: .noStore, footer: stopped)
                == "No post office. Window stopped")
        #expect(
            DisplayState.accessibilityValue(state: .noStore, footer: elsewhere)
                == "No post office. Window running elsewhere")
        #expect(
            DisplayState.accessibilityValue(state: .allClear, footer: stopped)
                == "All clear. Window stopped")
        #expect(
            DisplayState.accessibilityValue(state: .allClear, footer: elsewhere)
                == "All clear. Window running elsewhere")
    }

    @Test func accessibilityValueIsTheStateTextWithNoFooter() {
        let rows = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        for state in [rows, .allClear, .noStore, .failure] {
            #expect(
                DisplayState.accessibilityValue(state: state, footer: nil)
                    == state.accessibilityText)
        }
    }

    @Test func accessibilityValueIsTheFooterAloneWithNoState() {
        #expect(
            DisplayState.accessibilityValue(state: nil, footer: "Window stopped")
                == "Window stopped")
        #expect(
            DisplayState.accessibilityValue(state: nil, footer: "Window running elsewhere")
                == "Window running elsewhere")
        #expect(DisplayState.accessibilityValue(state: nil, footer: nil) == nil)
    }
}
