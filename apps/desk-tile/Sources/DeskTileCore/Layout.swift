import CoreGraphics

/// The tile's size and the metrics it draws with, in tile view coordinates
/// (origin bottom left). With no box rows it is today's 158 by 158 tile. With
/// box rows it uses smaller fonts and rows, three summary rows (the counts, or
/// `All clear` centred in their place) and then one row per box, grows taller
/// to fit them between the × row and the footer line, and grows wider, up to
/// 240 points, when the widest label needs it.
public struct TileLayout: Equatable, Sendable {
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
    static let summaryRows = 3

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
        guard boxRows > 0 else {
            size = CGSize(width: Self.side, height: Self.side)
            labelFontSize = 17
            countFontSize = 22
            statusFontSize = 20
            rowHeight = 36
            firstRowMidY = Self.side / 2 + 36
            statusMidY = Self.side / 2
            return
        }
        labelFontSize = Self.compactLabelFontSize
        countFontSize = 18
        statusFontSize = 18
        rowHeight = 26
        let rows = CGFloat(Self.summaryRows + boxRows)
        let height = max(Self.side, Self.topMargin + rows * rowHeight + Self.bottomMargin)
        let needed = Self.labelX + widestLabel.rounded(.up) + Self.countReserve + Self.rightInset
        size = CGSize(width: min(Self.maxWidth, max(Self.side, needed)), height: height)
        firstRowMidY = height - Self.topMargin - rowHeight / 2
        statusMidY = firstRowMidY - rowHeight
    }

    /// The vertical middle of row `index`: the summary rows are 0 to 2 and the
    /// box rows follow them.
    public func rowMidY(_ index: Int) -> CGFloat {
        firstRowMidY - CGFloat(index) * rowHeight
    }

    /// The width a label may take before it is truncated at the tail.
    public var labelMaxWidth: CGFloat {
        size.width - Self.labelX - Self.countReserve - Self.rightInset
    }
}
