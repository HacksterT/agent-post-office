import Foundation

/// The three counts `postoffice glance` prints.
public struct Counts: Equatable, Sendable {
    public let inLine: Int
    public let flagged: Int
    public let toSign: Int

    public init(inLine: Int, flagged: Int, toSign: Int) {
        self.inLine = inLine
        self.flagged = flagged
        self.toSign = toSign
    }

    /// Parses glance's stdout: exactly one JSON object with exactly the keys
    /// `in_line`, `flagged` and `to_sign`, each a non-negative JSON integer.
    /// Anything else gives nil.
    public static func parse(_ stdout: Data) -> Counts? {
        guard
            let object = try? JSONSerialization.jsonObject(with: stdout),
            let dictionary = object as? [String: Any],
            Set(dictionary.keys) == ["in_line", "flagged", "to_sign"],
            let inLine = count(dictionary["in_line"]),
            let flagged = count(dictionary["flagged"]),
            let toSign = count(dictionary["to_sign"])
        else { return nil }
        return Counts(inLine: inLine, flagged: flagged, toSign: toSign)
    }

    private static func count(_ value: Any?) -> Int? {
        // JSONSerialization gives booleans as CFBoolean and any number with a
        // fraction, an exponent or past Int64 as a float type.
        guard
            let number = value as? NSNumber,
            CFGetTypeID(number) != CFBooleanGetTypeID(),
            !CFNumberIsFloatType(number),
            number.int64Value >= 0
        else { return nil }
        return number.intValue
    }
}

/// What one glance run came to.
public enum GlanceOutcome: Equatable, Sendable {
    case counts(Counts)
    case noStore
    case failure

    static let noStorePrefix = "postoffice: no post office store at"

    /// Exit 0 with parseable stdout gives the counts; exit 1 with the
    /// no-store text on stderr gives `noStore`; anything else is a failure.
    public init(exitStatus: Int32, stdout: Data, stderr: Data) {
        if exitStatus == 0, let counts = Counts.parse(stdout) {
            self = .counts(counts)
        } else if exitStatus == 1,
            String(decoding: stderr, as: UTF8.self).hasPrefix(Self.noStorePrefix)
        {
            self = .noStore
        } else {
            self = .failure
        }
    }
}
