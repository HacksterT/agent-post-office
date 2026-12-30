/// One row of the tile: a label, its count as shown and its light. A box row
/// also carries its unopened count as shown, for VoiceOver.
public struct DisplayRow: Equatable, Sendable {
    public let label: String
    public let count: String
    public let lit: Bool
    public let unopened: String?

    public init(label: String, count: String, lit: Bool, unopened: String? = nil) {
        self.label = label
        self.count = count
        self.lit = lit
        self.unopened = unopened
    }
}

/// What the tile draws for a glance outcome: the five rows or `All clear`,
/// each followed by one row per agent box; or a status text with no box rows.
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
            let boxes = counts.boxes.map {
                DisplayRow(
                    label: $0.displayName, count: formatCount($0.count), lit: $0.unopened > 0,
                    unopened: formatCount($0.unopened))
            }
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

    /// The box rows, in glance's order; none for the two status texts.
    public var boxRows: [DisplayRow] {
        switch self {
        case .allClear(let boxes), .rows(_, let boxes): boxes
        case .noStore, .failure: []
        }
    }

    /// The text VoiceOver speaks: each row as `<label> <count>`, else the status
    /// text, then each box as `, <name> <count>, <unopened> unopened`.
    public var accessibilityText: String {
        var text = status ?? ""
        if case .rows(let rows, _) = self {
            text = rows.map { "\($0.label) \($0.count)" }.joined(separator: ", ")
        }
        for box in boxRows {
            text += ", \(box.label) \(box.count), \(box.unopened ?? "0") unopened"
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
