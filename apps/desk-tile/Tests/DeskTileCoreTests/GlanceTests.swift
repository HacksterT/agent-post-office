import Foundation
import Testing

@testable import DeskTileCore

private func parse(_ text: String) -> Counts? {
    Counts.parse(Data(text.utf8))
}

private let grok =
    #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2, "owed": 0}"#

/// A glance line with these five counts and these box entries.
private func line(
    _ counts: String = #""in_line": 0, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0"#,
    boxes: String
)
    -> String
{
    "{\(counts), \"boxes\": [\(boxes)]}"
}

private func box(_ name: String, count: Int, unopened: Int, owed: Int = 0) -> BoxCount {
    BoxCount(
        boxId: name.lowercased(), displayName: name, unopened: unopened, count: count, owed: owed)
}

/// What the tile shows for these counts and boxes.
private func shown(_ inLine: Int, _ flagged: Int, _ toSign: Int, _ boxes: BoxCount...)
    -> DisplayState
{
    DisplayState(.counts(Counts(inLine: inLine, flagged: flagged, toSign: toSign, boxes: boxes)))
}

@Suite struct ParsingTests {
    @Test func theGlanceObjectParsesToTheFiveCounts() {
        #expect(
            parse(
                #"{"in_line": 3, "flagged": 0, "to_sign": 12, "owed": 4, "to_answer": 5, "#
                    + #""boxes": []}"# + "\n")
                == Counts(inLine: 3, flagged: 0, toSign: 12, owed: 4, toAnswer: 5))
        #expect(
            parse(#"{"boxes":[],"to_answer":0,"owed":0,"to_sign":1,"in_line":0,"flagged":2}"#)
                == Counts(inLine: 0, flagged: 2, toSign: 1))
    }

    @Test func theBoxEntriesParseInOrder() {
        let text = line(
            boxes: grok + ", "
                + #"{"owed": 3, "count": 0, "unopened": 0, "display_name": "Hermes é", "#
                + #""box_id": "hermes"}"#)
        #expect(
            parse(text)
                == Counts(
                    inLine: 0, flagged: 0, toSign: 0,
                    boxes: [
                        BoxCount(boxId: "grok", displayName: "Grok", unopened: 1, count: 2),
                        BoxCount(
                            boxId: "hermes", displayName: "Hermes é", unopened: 0, count: 0,
                            owed: 3),
                    ]))
    }

    @Test(
        "Anything but the exact object is a failure",
        arguments: [
            #"{"in_line": 1, "flagged": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": -1, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 1.5, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": "1", "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": -1, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 1.5, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": "1", "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": true, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": null, "boxes": []}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": [], "extra": 0}"#,
            #"{"in_line": -1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1.5, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1.0, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 1e2, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": 99999999999999999999, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": "1", "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": true, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"{"in_line": null, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}"#,
            #"[1, 0, 0]"#,
            #"3"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []} {}"#,
            "",
            "\n",
            "not json",
        ])
    func rejected(_ text: String) {
        #expect(parse(text) == nil)
    }

    @Test(
        "A line without boxes, or with boxes that are not an array, is a failure",
        arguments: [
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": null}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": {}}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": "grok"}"#,
            #"{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": 0}"#,
        ])
    func missingOrMalformedBoxes(_ text: String) {
        #expect(parse(text) == nil)
    }

    @Test(
        "A malformed box entry is a failure",
        arguments: [
            #"{"display_name": "Grok", "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2, "owed": 0, "x": 0}"#,
            #"{"box_id": 7, "display_name": "Grok", "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": null, "display_name": "Grok", "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": true, "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": ["Grok"], "unopened": 1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": -1, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": -2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1.5, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2.0, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": true, "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": false, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": "1", "count": 2, "owed": 0}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2, "owed": -1}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2, "owed": 1.5}"#,
            #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2, "owed": null}"#,
            #"["grok", "Grok", 1, 2]"#,
            #""grok""#,
            #"null"#,
        ])
    func malformedBoxEntry(_ entry: String) {
        #expect(parse(line(boxes: entry)) == nil)
        #expect(parse(line(boxes: grok + ", " + entry)) == nil)
    }
}

@Suite struct OutcomeTests {
    private let good = Data(
        (#"{"in_line": 1, "flagged": 2, "to_sign": 3, "owed": 4, "to_answer": 5, "#
            + #""boxes": [\#(grok)]}"#).utf8)
    private let noStore = Data("postoffice: no post office store at /tmp/x\n".utf8)

    @Test func exitZeroWithGoodJSONGivesTheCounts() {
        #expect(
            GlanceOutcome(exitStatus: 0, stdout: good, stderr: Data())
                == .counts(
                    Counts(
                        inLine: 1, flagged: 2, toSign: 3, owed: 4, toAnswer: 5,
                        boxes: [box("Grok", count: 2, unopened: 1)])))
    }

    @Test func exitZeroWithBadJSONIsAFailure() {
        #expect(GlanceOutcome(exitStatus: 0, stdout: Data("{}".utf8), stderr: Data()) == .failure)
    }

    @Test func exitZeroWithTheThreeKeyLineIsAFailure() {
        let old = Data(#"{"in_line": 1, "flagged": 2, "to_sign": 3}"#.utf8)
        #expect(GlanceOutcome(exitStatus: 0, stdout: old, stderr: Data()) == .failure)
    }

    @Test func exitZeroWithALineFromBeforeOwedIsAFailure() {
        let old = Data(
            (#"{"in_line": 1, "flagged": 2, "to_sign": 3, "boxes": ["#
                + #"{"box_id": "grok", "display_name": "Grok", "unopened": 1, "count": 2}]}"#)
                .utf8)
        #expect(GlanceOutcome(exitStatus: 0, stdout: old, stderr: Data()) == .failure)
    }

    @Test func exitZeroWithALineFromBeforeToAnswerIsAFailure() {
        let old = Data(
            (#"{"in_line": 1, "flagged": 2, "to_sign": 3, "owed": 0, "boxes": ["# + grok + "]}")
                .utf8)
        #expect(GlanceOutcome(exitStatus: 0, stdout: old, stderr: Data()) == .failure)
    }

    @Test func exitZeroWithAMalformedBoxIsAFailure() {
        let bad = Data(line(boxes: #"{"box_id": "grok", "display_name": "Grok"}"#).utf8)
        #expect(GlanceOutcome(exitStatus: 0, stdout: bad, stderr: Data()) == .failure)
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
        #expect(state == .allClear(boxes: []))
        #expect(state.status == "All clear")
        #expect(state.boxRows.isEmpty)
    }

    @Test func anyCountShowsTheFiveRowsInOrderWithLightsOnNonzero() {
        let state = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        #expect(
            state
                == .rows(
                    [
                        DisplayRow(label: "To answer", count: "0", lit: false),
                        DisplayRow(label: "In line", count: "3", lit: true),
                        DisplayRow(label: "Flagged", count: "0", lit: false),
                        DisplayRow(label: "To sign", count: "1", lit: true),
                        DisplayRow(label: "Owed", count: "0", lit: false),
                    ], boxes: []))
        #expect(state.status == nil)
    }

    @Test func owedAloneShowsTheRowsWithItsLightOn() {
        let state = DisplayState(.counts(Counts(inLine: 0, flagged: 0, toSign: 0, owed: 2)))
        guard case .rows(let rows, _) = state else {
            Issue.record("owed above 0 is not all clear")
            return
        }
        #expect(rows.last == DisplayRow(label: "Owed", count: "2", lit: true))
        #expect(rows.dropLast().allSatisfy { !$0.lit })
        #expect(state.accessibilityText == "To answer 0, In line 0, Flagged 0, To sign 0, Owed 2")
    }

    @Test func toAnswerAloneShowsTheRowsWithItsLightOnInTheFirstRow() {
        let state = DisplayState(
            .counts(Counts(inLine: 0, flagged: 0, toSign: 0, owed: 0, toAnswer: 150)))
        guard case .rows(let rows, _) = state else {
            Issue.record("to answer above 0 is not all clear")
            return
        }
        #expect(rows.first == DisplayRow(label: "To answer", count: "99+", lit: true))
        #expect(rows.dropFirst().allSatisfy { !$0.lit })
        #expect(
            state.accessibilityText == "To answer 99+, In line 0, Flagged 0, To sign 0, Owed 0")
    }

    @Test func aBoxsOwnOwedCountChangesNothingShown() {
        let quiet = shown(0, 0, 0, box("Grok", count: 1, unopened: 0))
        let owing = shown(0, 0, 0, box("Grok", count: 1, unopened: 0, owed: 3))
        #expect(owing.boxRows == quiet.boxRows)
        #expect(owing.status == "All clear")
    }

    @Test func boxRowsFollowInGlanceOrderLitOnlyWhenUnopened() {
        let boxes = [
            box("Zed", count: 2, unopened: 1),
            box("Hermes", count: 0, unopened: 0),
            box("Grok", count: 3, unopened: 0),
        ]
        let state = DisplayState(
            .counts(Counts(inLine: 3, flagged: 0, toSign: 1, boxes: boxes)))
        let expected = [
            DisplayRow(label: "Zed", count: "2", lit: true, unopened: "1"),
            DisplayRow(label: "Grok", count: "3", lit: false, unopened: "0"),
            DisplayRow(label: "Hermes", count: "0", lit: false, unopened: "0", collapsed: true),
        ]
        #expect(state.boxRows == expected)
        guard case .rows(let rows, let boxRows) = state else {
            Issue.record("expected rows")
            return
        }
        #expect(rows.map(\.label) == ["To answer", "In line", "Flagged", "To sign", "Owed"])
        #expect(boxRows == expected)
    }

    @Test func allFullBoxesKeepGlanceOrderWithNoCollapsedRows() {
        let state = shown(
            1, 0, 0, box("Zed", count: 1, unopened: 0), box("Ezra", count: 4, unopened: 2))
        #expect(state.boxRows.map(\.label) == ["Zed", "Ezra"])
        #expect(state.fullBoxRows == state.boxRows)
        #expect(state.collapsedBoxRows.isEmpty)
        #expect(state.boxRows.allSatisfy { !$0.collapsed })
    }

    @Test func allEmptyBoxesCollapseInGlanceOrderUnlit() {
        let state = shown(
            0, 0, 0, box("Zed", count: 0, unopened: 0), box("Ezra", count: 0, unopened: 0))
        #expect(state.fullBoxRows.isEmpty)
        #expect(state.collapsedBoxRows == state.boxRows)
        #expect(state.boxRows.map(\.label) == ["Zed", "Ezra"])
        #expect(state.boxRows.allSatisfy { $0.collapsed && !$0.lit })
        #expect(state.accessibilityText == "All clear, Zed empty, Ezra empty")
    }

    @Test func aMixDrawsTheFullRowsThenTheCollapsedOnesEachInGlanceOrder() {
        let state = shown(
            3, 0, 0,
            box("a", count: 0, unopened: 0), box("b", count: 2, unopened: 1),
            box("c", count: 0, unopened: 0), box("d", count: 5, unopened: 0),
            box("e", count: 0, unopened: 0))
        #expect(state.boxRows.map(\.label) == ["b", "d", "a", "c", "e"])
        #expect(state.fullBoxRows.map(\.label) == ["b", "d"])
        #expect(state.collapsedBoxRows.map(\.label) == ["a", "c", "e"])
        #expect(state.boxRows.map(\.lit) == [true, false, false, false, false])
        #expect(
            state.accessibilityText
                == "To answer 0, In line 3, Flagged 0, To sign 0, Owed 0, b 2, 1 unopened, d 5, 0 unopened, a empty, c empty, e empty"
        )
    }

    @Test func boxRowsShowUnderAllClear() {
        let state = shown(0, 0, 0, box("Grok", count: 1, unopened: 1))
        let row = DisplayRow(label: "Grok", count: "1", lit: true, unopened: "1")
        #expect(state == .allClear(boxes: [row]))
        #expect(state.status == "All clear")
    }

    @Test func boxCountsOver99ShowAs99Plus() {
        let state = shown(
            0, 0, 0, box("Grok", count: 150, unopened: 120), box("Ezra", count: 99, unopened: 99))
        #expect(state.boxRows.map(\.count) == ["99+", "99"])
        #expect(state.boxRows.map(\.unopened) == ["99+", "99"])
        #expect(
            state.accessibilityText == "All clear, Grok 99+, 99+ unopened, Ezra 99, 99 unopened")
    }

    @Test func noStoreSaysNoPostOffice() {
        #expect(DisplayState(.noStore) == .noStore)
        #expect(DisplayState(.noStore).status == "No post office")
        #expect(DisplayState(.noStore).boxRows.isEmpty)
    }

    @Test func failureSaysItCantReadAndCarriesNoCounts() {
        let state = DisplayState(.failure)
        #expect(state == .failure)
        #expect(state.status == "Can't read the post office")
        #expect(state.boxRows.isEmpty)
        if case .rows = state { Issue.record("a failure must not carry counts") }
    }

    @Test func formatting() {
        #expect(formatCount(0) == "0")
        #expect(formatCount(7) == "7")
        #expect(formatCount(99) == "99")
        #expect(formatCount(100) == "99+")
        #expect(formatCount(5000) == "99+")
        let state = DisplayState(.counts(Counts(inLine: 100, flagged: 99, toSign: 0)))
        guard case .rows(let rows, _) = state else {
            Issue.record("expected rows")
            return
        }
        #expect(rows.map(\.count) == ["0", "99+", "99", "0", "0"])
    }

    @Test func accessibilityTextReadsTheRowsInOrder() {
        let state = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        #expect(state.accessibilityText == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0")
    }

    @Test func accessibilityTextReadsEachBoxAfterTheRows() {
        let one = shown(3, 0, 1, box("grok", count: 2, unopened: 1))
        #expect(one.accessibilityText == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0, grok 2, 1 unopened")
        let two = shown(
            3, 0, 1, box("hermes", count: 0, unopened: 0), box("grok", count: 2, unopened: 1))
        #expect(
            two.accessibilityText
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0, grok 2, 1 unopened, hermes empty")
    }

    @Test func accessibilityTextReadsEachBoxAfterAllClear() {
        let state = shown(0, 0, 0, box("grok", count: 2, unopened: 0))
        #expect(state.accessibilityText == "All clear, grok 2, 0 unopened")
    }

    @Test func accessibilityTextCapsCountsAsDrawn() {
        let state = DisplayState(.counts(Counts(inLine: 100, flagged: 99, toSign: 0)))
        #expect(state.accessibilityText == "To answer 0, In line 99+, Flagged 99, To sign 0, Owed 0")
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
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0. Window stopped")
        #expect(
            DisplayState.accessibilityValue(
                state: state, footer: WindowSupervisor.State.elsewhere.footer)
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0. Window running elsewhere")
    }

    @Test func accessibilityValueAddsTheFooterAfterTheBoxes() {
        let state = shown(3, 0, 1, box("grok", count: 2, unopened: 1))
        #expect(
            DisplayState.accessibilityValue(
                state: state, footer: WindowSupervisor.State.stopped.footer)
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0, grok 2, 1 unopened. Window stopped")
        #expect(
            DisplayState.accessibilityValue(state: state, footer: nil)
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0, grok 2, 1 unopened")
        let mixed = shown(
            3, 0, 1, box("ezra", count: 0, unopened: 0), box("grok", count: 2, unopened: 1))
        #expect(
            DisplayState.accessibilityValue(
                state: mixed, footer: WindowSupervisor.State.stopped.footer)
                == "To answer 0, In line 3, Flagged 0, To sign 1, Owed 0, grok 2, 1 unopened, ezra empty. Window stopped")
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
            DisplayState.accessibilityValue(state: .allClear(boxes: []), footer: stopped)
                == "All clear. Window stopped")
        #expect(
            DisplayState.accessibilityValue(state: .allClear(boxes: []), footer: elsewhere)
                == "All clear. Window running elsewhere")
    }

    @Test func accessibilityValueIsTheStateTextWithNoFooter() {
        let rows = DisplayState(.counts(Counts(inLine: 3, flagged: 0, toSign: 1)))
        for state in [rows, .allClear(boxes: []), .noStore, .failure] {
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
