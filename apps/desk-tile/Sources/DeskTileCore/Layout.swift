import CoreGraphics

/// The tile's size and the metrics it draws with, in tile view coordinates
/// (origin bottom left). Five summary rows (the counts, or `All clear` centred
/// in their place) fill the space between the × row and the footer line. With
/// no box rows it is the 158 by 184 tile with its larger fonts. With box rows
/// it uses smaller fonts, draws a brass rule under the summary rows, then the
/// full box rows (26 points each) and the collapsed ones (16 points each),
/// grows taller to fit them, and grows wider, up to 240 points, when the
/// widest label needs it.
public struct TileLayout: Equatable, Sendable {
    /// The tile's least width, and the side of the square tile saved
    /// positions from before `TilePosition` were made for.
    public static let side: CGFloat = 158
    public static let maxWidth: CGFloat = 240
    /// Where a row's light sits, and where its label starts.
    public static let lightX: CGFloat = 20
    public static let labelX: CGFloat = 36
    /// The gap from the count's right edge to the tile's right edge.
    public static let rightInset: CGFloat = 18
    /// Room kept right of a label for the gap and the widest count (`99+`).
    public static let countReserve: CGFloat = 36
    /// The × row above the rows and the footer line below them.
    public static let topMargin: CGFloat = QuitButton.inset + QuitButton.side
    public static let bottomMargin: CGFloat = 28
    public static let summaryRows = 5
    /// The height of a summary row and of a full box row.
    public static let rowHeight: CGFloat = 26
    /// The height of a collapsed box row.
    public static let collapsedRowHeight: CGFloat = 16
    /// The brass rule between the summary rows and the box rows: its
    /// thickness and the space above and below it.
    public static let ruleThickness: CGFloat = 1
    public static let ruleGap: CGFloat = 4
    /// The tile's least height: the five summary rows between the × row and
    /// the footer line, 184 points.
    public static let minHeight: CGFloat =
        topMargin + CGFloat(summaryRows) * rowHeight + bottomMargin

    /// The label font size full box labels are measured at for `widestLabel`.
    public static let compactLabelFontSize: CGFloat = 15
    /// The label font size of a collapsed box row.
    public static let collapsedLabelFontSize: CGFloat = 12

    public let size: CGSize
    public let labelFontSize: CGFloat
    public let countFontSize: CGFloat
    public let statusFontSize: CGFloat
    public let rowHeight: CGFloat
    public let fullRows: Int
    public let collapsedRows: Int
    /// The vertical middle of the first summary row.
    public let firstRowMidY: CGFloat
    /// The vertical middle of the status text.
    public let statusMidY: CGFloat
    /// The vertical middle of the brass rule, or nil with no box rows.
    public let ruleMidY: CGFloat?

    /// `widestLabel` is the width of the widest box label, each in the font
    /// its row is drawn in (full or collapsed); it counts only when there are
    /// box rows.
    public init(fullRows: Int, collapsedRows: Int, widestLabel: CGFloat) {
        rowHeight = Self.rowHeight
        self.fullRows = fullRows
        self.collapsedRows = collapsedRows
        let hasBoxes = fullRows + collapsedRows > 0
        if hasBoxes {
            labelFontSize = Self.compactLabelFontSize
            countFontSize = 18
            statusFontSize = 18
        } else {
            labelFontSize = 17
            countFontSize = 22
            statusFontSize = 20
        }
        let rule = hasBoxes ? 2 * Self.ruleGap + Self.ruleThickness : 0
        let content =
            CGFloat(Self.summaryRows + fullRows) * rowHeight + rule
            + CGFloat(collapsedRows) * Self.collapsedRowHeight
        let height = max(Self.minHeight, Self.topMargin + content + Self.bottomMargin)
        let needed = Self.labelX + widestLabel.rounded(.up) + Self.countReserve + Self.rightInset
        let width = hasBoxes ? min(Self.maxWidth, max(Self.side, needed)) : Self.side
        size = CGSize(width: width, height: height)
        firstRowMidY = height - Self.topMargin - rowHeight / 2
        // The middle of the summary rows: the third of the five.
        statusMidY = firstRowMidY - CGFloat(Self.summaryRows - 1) * rowHeight / 2
        let summaryBottom = height - Self.topMargin - CGFloat(Self.summaryRows) * rowHeight
        ruleMidY = hasBoxes ? summaryBottom - Self.ruleGap - Self.ruleThickness / 2 : nil
    }

    /// The vertical middle of summary row `index`, 0 to 4.
    public func rowMidY(_ index: Int) -> CGFloat {
        firstRowMidY - CGFloat(index) * rowHeight
    }

    /// The top of the first box row: below the summary rows and the rule.
    public var boxRowsTop: CGFloat {
        size.height - Self.topMargin - CGFloat(Self.summaryRows) * rowHeight - 2 * Self.ruleGap
            - Self.ruleThickness
    }

    /// The height of box row `index`: full rows come first, then collapsed.
    public func boxRowHeight(_ index: Int) -> CGFloat {
        index < fullRows ? rowHeight : Self.collapsedRowHeight
    }

    /// The vertical middle of box row `index`, counting the full rows first
    /// and then the collapsed ones.
    public func boxRowMidY(_ index: Int) -> CGFloat {
        let full = CGFloat(min(index, fullRows))
        let collapsed = CGFloat(max(0, index - fullRows))
        let above = full * rowHeight + collapsed * Self.collapsedRowHeight
        return boxRowsTop - above - boxRowHeight(index) / 2
    }

    /// The left and right ends of the brass rule: the row margins.
    public var ruleMinX: CGFloat { Self.lightX }
    public var ruleMaxX: CGFloat { size.width - Self.rightInset }

    /// The width a label may take before it is truncated at the tail.
    public var labelMaxWidth: CGFloat {
        size.width - Self.labelX - Self.countReserve - Self.rightInset
    }
}
