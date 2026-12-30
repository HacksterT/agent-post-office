/// One row of the tile: a label, its count as shown and its light. A box row
/// also carries its unopened count as shown, for VoiceOver. A collapsed row is
/// an agent box with nothing in line: drawn short and dim, its name only.
public struct DisplayRow: Equatable, Sendable {
    public let label: String
    public let count: String
    public let lit: Bool
    public let unopened: String?
    public let collapsed: Bool

    public init(
        label: String, count: String, lit: Bool, unopened: String? = nil, collapsed: Bool = false
    ) {
        self.label = label
        self.count = count
        self.lit = lit
        self.unopened = unopened
        self.collapsed = collapsed
    }
}

/// What the tile draws for a glance outcome: the five rows or `All clear`,
/// each followed by one row per agent box (the full rows of boxes with letters
/// in line, then the collapsed rows of empty boxes, each group in glance's
/// order); or a status text with no box rows.
public enum DisplayState: Equatable, Sendable {
    case allClear(boxes: [DisplayRow])
    case rows([DisplayRow], boxes: [DisplayRow])
    case noStore
    case failure

    public init(_ outcome: GlanceOutcome) {
        switch outcome {
        case .counts(let counts):
            // `To answer` leads: the letters waiting on Troy's own reply.
            let values = [
                ("To answer", counts.toAnswer), ("In line", counts.inLine),
                ("Flagged", counts.flagged), ("To sign", counts.toSign), ("Owed", counts.owed),
            ]
            let full = counts.boxes.filter { $0.count > 0 }.map {
                DisplayRow(
                    label: $0.displayName, count: formatCount($0.count), lit: $0.unopened > 0,
                    unopened: formatCount($0.unopened))
            }
            let collapsed = counts.boxes.filter { $0.count == 0 }.map {
                DisplayRow(
                    label: $0.displayName, count: "0", lit: false,
                    unopened: formatCount($0.unopened), collapsed: true)
            }
            let boxes = full + collapsed
            if values.allSatisfy({ $0.1 == 0 }) {
                self = .allClear(boxes: boxes)
            } else {
                self = .rows(
                    values.map { DisplayRow(label: $0.0, count: formatCount($0.1), lit: $0.1 > 0) },
                    boxes: boxes)
            }
        case .noStore:
            self = .noStore
        case .failure:
            self = .failure
        }
    }

    /// The status text shown in place of the rows, or nil when the rows show.
    public var status: String? {
        switch self {
        case .allClear: "All clear"
        case .rows: nil
        case .noStore: "No post office"
        case .failure: "Can't read the post office"
        }
    }

    /// The box rows, full then collapsed; none for the two status texts.
    public var boxRows: [DisplayRow] {
        switch self {
        case .allClear(let boxes), .rows(_, let boxes): boxes
        case .noStore, .failure: []
        }
    }

    /// The box rows drawn full, for boxes with letters in line.
    public var fullBoxRows: [DisplayRow] { boxRows.filter { !$0.collapsed } }

    /// The box rows drawn collapsed, for boxes with nothing in line.
    public var collapsedBoxRows: [DisplayRow] { boxRows.filter(\.collapsed) }

    /// The text VoiceOver speaks: each row as `<label> <count>`, else the status
    /// text, then each full box as `, <name> <count>, <unopened> unopened` and
    /// each collapsed one as `, <name> empty`.
    public var accessibilityText: String {
        var text = status ?? ""
        if case .rows(let rows, _) = self {
            text = rows.map { "\($0.label) \($0.count)" }.joined(separator: ", ")
        }
        for box in boxRows {
            if box.collapsed {
                text += ", \(box.label) empty"
            } else {
                text += ", \(box.label) \(box.count), \(box.unopened ?? "0") unopened"
            }
        }
        return text
    }

    /// The tile's accessibility value: the state text, then `. <footer>` when a
    /// footer shows; the footer alone before the first glance answer.
    public static func accessibilityValue(state: DisplayState?, footer: String?) -> String? {
        switch (state, footer) {
        case (let state?, let footer?): "\(state.accessibilityText). \(footer)"
        case (let state?, nil): state.accessibilityText
        case (nil, let footer?): footer
        case (nil, nil): nil
        }
    }
}

/// A count of 0 to 99 as its digits; anything over 99 as `99+`.
public func formatCount(_ count: Int) -> String {
    count > 99 ? "99+" : String(count)
}
