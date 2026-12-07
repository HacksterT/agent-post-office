/// One row of the tile: a label, its count as shown and its light.
public struct DisplayRow: Equatable, Sendable {
    public let label: String
    public let count: String
    public let lit: Bool
}

/// What the tile draws for a glance outcome.
public enum DisplayState: Equatable, Sendable {
    case allClear
    case rows([DisplayRow])
    case noStore
    case failure

    public init(_ outcome: GlanceOutcome) {
        switch outcome {
        case .counts(let counts):
            let values = [
                ("In line", counts.inLine), ("Flagged", counts.flagged), ("To sign", counts.toSign),
            ]
            if values.allSatisfy({ $0.1 == 0 }) {
                self = .allClear
            } else {
                self = .rows(
                    values.map { DisplayRow(label: $0.0, count: formatCount($0.1), lit: $0.1 > 0) })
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

    /// The text VoiceOver speaks: each row as `<label> <count>`, else the status text.
    public var accessibilityText: String {
        if case .rows(let rows) = self {
            return rows.map { "\($0.label) \($0.count)" }.joined(separator: ", ")
        }
        return status ?? ""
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
