import CoreGraphics
import Testing

@testable import DeskTileCore

@Suite struct LayoutTests {
    @Test func noBoxRowsIsThe158By184Tile() {
        for widest in [CGFloat(0), 60, 500] {
            let layout = TileLayout(fullRows: 0, collapsedRows: 0, widestLabel: widest)
            #expect(layout.size == CGSize(width: 158, height: 184))
            #expect(layout.labelFontSize == 17)
            #expect(layout.countFontSize == 22)
            #expect(layout.statusFontSize == 20)
            #expect(layout.rowHeight == 26)
            #expect((0..<5).map(layout.rowMidY) == [145, 119, 93, 67, 41])
            #expect(layout.statusMidY == 93)
        }
    }

    @Test func theFiveSummaryRowsFitTheTileWithNoBoxRows() {
        let layout = TileLayout(fullRows: 0, collapsedRows: 0, widestLabel: 0)
        let bounds = CGRect(origin: .zero, size: layout.size)
        let top = layout.rowMidY(0) + layout.rowHeight / 2
        let bottom = layout.rowMidY(TileLayout.summaryRows - 1) - layout.rowHeight / 2
        #expect(TileLayout.summaryRows == 5)
        #expect(TileLayout.minHeight == 184)
        #expect(top == QuitButton.rect(in: bounds).minY)
        #expect(bottom == TileLayout.bottomMargin)
    }

    @Test func boxRowsUseSmallerFonts() {
        let layout = TileLayout(fullRows: 1, collapsedRows: 0, widestLabel: 40)
        #expect(layout.labelFontSize == 15)
        #expect(layout.countFontSize == 18)
        #expect(layout.rowHeight == 26)
        #expect(layout.labelFontSize < 17 && layout.countFontSize < 22)
    }

    @Test func eachBoxRowMakesTheTileTallerAndNeverShorterThan184() {
        var previous = TileLayout(fullRows: 1, collapsedRows: 0, widestLabel: 40).size.height
        #expect(previous == 219)
        for rows in 2...12 {
            let height = TileLayout(fullRows: rows, collapsedRows: 0, widestLabel: 40).size.height
            #expect(height > previous)
            #expect(height >= 184)
            previous = height
        }
    }

    @Test func everyRowFitsBetweenTheQuitRowAndTheFooterLine() {
        for boxes in 1...10 {
            let layout = TileLayout(fullRows: boxes, collapsedRows: 0, widestLabel: 40)
            let bounds = CGRect(origin: .zero, size: layout.size)
            let top = layout.rowMidY(0) + layout.rowHeight / 2
            let bottom = layout.boxRowMidY(boxes - 1) - layout.rowHeight / 2
            #expect(top <= QuitButton.rect(in: bounds).minY)
            #expect(bottom == TileLayout.bottomMargin)
            #expect(
                layout.size.height
                    == 26 + CGFloat(5 + boxes) * 26 + 9 + 28)
        }
    }

    @Test func allClearSitsInTheMiddleOfTheFiveSummaryRows() {
        for boxes in [0, 2] {
            let layout = TileLayout(fullRows: boxes, collapsedRows: 0, widestLabel: 40)
            #expect(layout.statusMidY == layout.rowMidY(2))
            #expect(
                layout.statusMidY
                    == (layout.rowMidY(0) + layout.rowMidY(TileLayout.summaryRows - 1)) / 2)
        }
    }

    @Test func theWidthIs158ForShortLabels() {
        for widest in [CGFloat(0), 30, 68] {
            #expect(TileLayout(fullRows: 2, collapsedRows: 0, widestLabel: widest).size.width == 158)
        }
    }

    @Test func theWidthGrowsForAWideLabelUpTo240() {
        let narrow = TileLayout(fullRows: 2, collapsedRows: 0, widestLabel: 68).size.width
        let wide = TileLayout(fullRows: 2, collapsedRows: 0, widestLabel: 100).size.width
        let wider = TileLayout(fullRows: 2, collapsedRows: 0, widestLabel: 140).size.width
        #expect(narrow == 158)
        #expect(wide > 158 && wide < 240)
        #expect(wider > wide)
        #expect(wide == 190)
        for widest in [CGFloat(150), 151, 400, 10_000] {
            #expect(TileLayout(fullRows: 2, collapsedRows: 0, widestLabel: widest).size.width == 240)
        }
    }

    @Test func aLabelFitsItsSpaceUntilTheCap() {
        let fits = TileLayout(fullRows: 1, collapsedRows: 0, widestLabel: 120)
        #expect(fits.labelMaxWidth >= 120)
        let capped = TileLayout(fullRows: 1, collapsedRows: 0, widestLabel: 400)
        #expect(capped.labelMaxWidth == 150)
    }

    @Test func allFullBoxRowsAre26PointsEachUnderTheRule() {
        let layout = TileLayout(fullRows: 3, collapsedRows: 0, widestLabel: 40)
        // 26 + 130 + 9 + 78 + 28
        #expect(layout.size == CGSize(width: 158, height: 271))
        #expect(layout.ruleMidY == 110.5)
        #expect(layout.boxRowsTop == 106)
        #expect(
            (0..<3).map(layout.boxRowMidY) == [93, 67, 41])
        #expect((0..<3).map(layout.boxRowHeight) == [26, 26, 26])
    }

    @Test func allCollapsedBoxRowsAre16PointsEach() {
        let layout = TileLayout(fullRows: 0, collapsedRows: 4, widestLabel: 40)
        // 26 + 130 + 9 + 64 + 28
        #expect(layout.size.height == 257)
        #expect(layout.labelFontSize == 15)
        #expect(TileLayout.collapsedLabelFontSize == 12)
        #expect(
            (0..<4).map(layout.boxRowMidY) == [84, 68, 52, 36])
        #expect((0..<4).map(layout.boxRowHeight) == [16, 16, 16, 16])
        #expect(layout.boxRowMidY(3) - 8 == TileLayout.bottomMargin)
    }

    @Test func aMixPutsTheFullRowsFirstThenTheCollapsedOnes() {
        let layout = TileLayout(fullRows: 2, collapsedRows: 3, widestLabel: 40)
        // The × row, five summary rows, the rule, two full rows, three collapsed
        // rows and the footer line: 26 + 130 + 9 + 52 + 48 + 28.
        #expect(layout.size.height == 293)
        #expect(layout.boxRowsTop == 128)
        #expect((0..<5).map(layout.boxRowMidY) == [115, 89, 68, 52, 36])
        #expect((0..<5).map(layout.boxRowHeight) == [26, 26, 16, 16, 16])
        #expect(layout.boxRowMidY(4) - 8 == TileLayout.bottomMargin)
    }

    @Test func theRuleSitsBetweenTheSummaryRowsAndTheBoxRows() {
        for (full, collapsed) in [(1, 0), (0, 1), (2, 3)] {
            let layout = TileLayout(fullRows: full, collapsedRows: collapsed, widestLabel: 40)
            guard let rule = layout.ruleMidY else {
                Issue.record("box rows need the rule")
                continue
            }
            let summaryBottom = layout.rowMidY(4) - layout.rowHeight / 2
            #expect(summaryBottom - rule == TileLayout.ruleGap + TileLayout.ruleThickness / 2)
            #expect(rule - layout.boxRowsTop == TileLayout.ruleGap + TileLayout.ruleThickness / 2)
            #expect(TileLayout.ruleThickness == 1 && TileLayout.ruleGap == 4)
            #expect(layout.ruleMinX == TileLayout.lightX)
            #expect(layout.ruleMaxX == layout.size.width - TileLayout.rightInset)
        }
    }

    @Test func thereIsNoRuleWithoutBoxRows() {
        let layout = TileLayout(fullRows: 0, collapsedRows: 0, widestLabel: 100)
        #expect(layout.ruleMidY == nil)
        #expect(layout.size == CGSize(width: 158, height: 184))
    }

    @Test func aLongCollapsedLabelWidensTheTileUpTo240() {
        #expect(TileLayout(fullRows: 0, collapsedRows: 2, widestLabel: 60).size.width == 158)
        #expect(TileLayout(fullRows: 0, collapsedRows: 2, widestLabel: 100).size.width == 190)
        #expect(TileLayout(fullRows: 1, collapsedRows: 2, widestLabel: 100).size.width == 190)
        let capped = TileLayout(fullRows: 0, collapsedRows: 2, widestLabel: 400)
        #expect(capped.size.width == 240)
        #expect(capped.labelMaxWidth == 150)
    }
}
