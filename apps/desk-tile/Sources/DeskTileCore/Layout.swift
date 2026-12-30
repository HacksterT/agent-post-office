import CoreGraphics

/// The tile's size and the metrics it draws with, in tile view coordinates
/// (origin bottom left). Five summary rows (the counts, or `All clear` centred
/// in their place) fill the space between the × row and the footer line. With
/// no box rows it is the 158 by 184 tile with its larger fonts. With box rows
/// it uses smaller fonts, adds one row per box after the summary rows, grows
/// taller to fit them, and grows wider, up to 240 points, when the widest
/// label needs it.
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
    /// Every row's height.
    public static let rowHeight: CGFloat = 26
    /// The tile's least height: the five summary rows between the × row and
    /// the footer line, 184 points.
    public static let minHeight: CGFloat =
        topMargin + CGFloat(summaryRows) * rowHeight + bottomMargin

    /// The label font size box labels are measured at for `widestLabel`.
    public static let compactLabelFontSize: CGFloat = 15

    public let size: CGSize
    public let labelFontSize: CGFloat
    public let countFontSize: CGFloat
    public let statusFontSize: CGFloat
    public let rowHeight: CGFloat
    /// The vertical middle of the first summary row.
    public let firstRowMidY: CGFloat
    /// The vertical middle of the status text.
    public let statusMidY: CGFloat

    /// `widestLabel` is the width of the widest box label in the compact label
    /// font; it counts only when there are box rows.
    public init(boxRows: Int, widestLabel: CGFloat) {
        rowHeight = Self.rowHeight
        if boxRows > 0 {
            labelFontSize = Self.compactLabelFontSize
            countFontSize = 18
            statusFontSize = 18
        } else {
            labelFontSize = 17
            countFontSize = 22
            statusFontSize = 20
        }
        let rows = CGFloat(Self.summaryRows + boxRows)
        let height = max(Self.minHeight, Self.topMargin + rows * rowHeight + Self.bottomMargin)
        let needed = Self.labelX + widestLabel.rounded(.up) + Self.countReserve + Self.rightInset
        let width = boxRows > 0 ? min(Self.maxWidth, max(Self.side, needed)) : Self.side
        size = CGSize(width: width, height: height)
        firstRowMidY = height - Self.topMargin - rowHeight / 2
        // The middle of the summary rows: the third of the five.
        statusMidY = firstRowMidY - CGFloat(Self.summaryRows - 1) * rowHeight / 2
    }

    /// The vertical middle of row `index`: the summary rows are 0 to 4 and the
    /// box rows follow them.
    public func rowMidY(_ index: Int) -> CGFloat {
        firstRowMidY - CGFloat(index) * rowHeight
    }

    /// The width a label may take before it is truncated at the tail.
    public var labelMaxWidth: CGFloat {
        size.width - Self.labelX - Self.countReserve - Self.rightInset
    }
}
