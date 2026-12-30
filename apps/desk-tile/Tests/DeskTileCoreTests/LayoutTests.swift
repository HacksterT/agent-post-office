import CoreGraphics
import Testing

@testable import DeskTileCore

@Suite struct LayoutTests {
    @Test func noBoxRowsIsThe158By184Tile() {
        for widest in [CGFloat(0), 60, 500] {
            let layout = TileLayout(boxRows: 0, widestLabel: widest)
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
        let layout = TileLayout(boxRows: 0, widestLabel: 0)
        let bounds = CGRect(origin: .zero, size: layout.size)
        let top = layout.rowMidY(0) + layout.rowHeight / 2
        let bottom = layout.rowMidY(TileLayout.summaryRows - 1) - layout.rowHeight / 2
        #expect(TileLayout.summaryRows == 5)
        #expect(TileLayout.minHeight == 184)
        #expect(top == QuitButton.rect(in: bounds).minY)
        #expect(bottom == TileLayout.bottomMargin)
    }

    @Test func boxRowsUseSmallerFonts() {
        let layout = TileLayout(boxRows: 1, widestLabel: 40)
        #expect(layout.labelFontSize == 15)
        #expect(layout.countFontSize == 18)
        #expect(layout.rowHeight == 26)
        #expect(layout.labelFontSize < 17 && layout.countFontSize < 22)
    }

    @Test func eachBoxRowMakesTheTileTallerAndNeverShorterThan184() {
        var previous = TileLayout(boxRows: 1, widestLabel: 40).size.height
        #expect(previous == 210)
        for rows in 2...12 {
            let height = TileLayout(boxRows: rows, widestLabel: 40).size.height
            #expect(height > previous)
            #expect(height >= 184)
            previous = height
        }
    }

    @Test func everyRowFitsBetweenTheQuitRowAndTheFooterLine() {
        for boxes in 1...10 {
            let layout = TileLayout(boxRows: boxes, widestLabel: 40)
            let bounds = CGRect(origin: .zero, size: layout.size)
            let top = layout.rowMidY(0) + layout.rowHeight / 2
            let bottom = layout.rowMidY(4 + boxes) - layout.rowHeight / 2
            #expect(top <= QuitButton.rect(in: bounds).minY)
            #expect(bottom >= TileLayout.bottomMargin)
            #expect(
                layout.size.height
                    == TileLayout.topMargin + CGFloat(5 + boxes) * 26 + TileLayout.bottomMargin)
        }
    }

    @Test func allClearSitsInTheMiddleOfTheFiveSummaryRows() {
        for boxes in [0, 2] {
            let layout = TileLayout(boxRows: boxes, widestLabel: 40)
            #expect(layout.statusMidY == layout.rowMidY(2))
            #expect(
                layout.statusMidY
                    == (layout.rowMidY(0) + layout.rowMidY(TileLayout.summaryRows - 1)) / 2)
        }
    }

    @Test func theWidthIs158ForShortLabels() {
        for widest in [CGFloat(0), 30, 68] {
            #expect(TileLayout(boxRows: 2, widestLabel: widest).size.width == 158)
        }
    }

    @Test func theWidthGrowsForAWideLabelUpTo240() {
        let narrow = TileLayout(boxRows: 2, widestLabel: 68).size.width
        let wide = TileLayout(boxRows: 2, widestLabel: 100).size.width
        let wider = TileLayout(boxRows: 2, widestLabel: 140).size.width
        #expect(narrow == 158)
        #expect(wide > 158 && wide < 240)
        #expect(wider > wide)
        #expect(wide == 190)
        for widest in [CGFloat(150), 151, 400, 10_000] {
            #expect(TileLayout(boxRows: 2, widestLabel: widest).size.width == 240)
        }
    }

    @Test func aLabelFitsItsSpaceUntilTheCap() {
        let fits = TileLayout(boxRows: 1, widestLabel: 120)
        #expect(fits.labelMaxWidth >= 120)
        let capped = TileLayout(boxRows: 1, widestLabel: 400)
        #expect(capped.labelMaxWidth == 150)
    }
}
