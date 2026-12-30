import Foundation

/// One agent box as glance lists it: its unopened and its waiting letters,
/// and the replies it owes that are overdue.
public struct BoxCount: Equatable, Sendable {
    public let boxId: String
    public let displayName: String
    public let unopened: Int
    public let count: Int
    public let owed: Int

    public init(boxId: String, displayName: String, unopened: Int, count: Int, owed: Int = 0) {
        self.boxId = boxId
        self.displayName = displayName
        self.unopened = unopened
        self.count = count
        self.owed = owed
    }
}

/// The five counts `postoffice glance` prints, and its agent boxes in order.
public struct Counts: Equatable, Sendable {
    public let inLine: Int
    public let flagged: Int
    public let toSign: Int
    public let owed: Int
    public let toAnswer: Int
    public let boxes: [BoxCount]

    public init(
        inLine: Int, flagged: Int, toSign: Int, owed: Int = 0, toAnswer: Int = 0,
        boxes: [BoxCount] = []
    ) {
        self.inLine = inLine
        self.flagged = flagged
        self.toSign = toSign
        self.owed = owed
        self.toAnswer = toAnswer
        self.boxes = boxes
    }

    /// Parses glance's stdout: exactly one JSON object with exactly the keys
    /// `in_line`, `flagged`, `to_sign`, `owed` and `to_answer`, each a
    /// non-negative JSON integer, and `boxes`, an array of objects with
    /// exactly the keys `box_id` and `display_name` (strings), `unopened`,
    /// `count` and `owed` (non-negative JSON integers). Anything else gives nil.
    public static func parse(_ stdout: Data) -> Counts? {
        guard
            let object = try? JSONSerialization.jsonObject(with: stdout),
            let dictionary = object as? [String: Any],
            Set(dictionary.keys)
                == ["in_line", "flagged", "to_sign", "owed", "to_answer", "boxes"],
            let inLine = count(dictionary["in_line"]),
            let flagged = count(dictionary["flagged"]),
            let toSign = count(dictionary["to_sign"]),
            let owed = count(dictionary["owed"]),
            let toAnswer = count(dictionary["to_answer"]),
            let entries = dictionary["boxes"] as? [Any]
        else { return nil }
        var boxes: [BoxCount] = []
        for entry in entries {
            guard let box = boxCount(entry) else { return nil }
            boxes.append(box)
        }
        return Counts(
            inLine: inLine, flagged: flagged, toSign: toSign, owed: owed, toAnswer: toAnswer,
            boxes: boxes)
    }

    private static func boxCount(_ value: Any) -> BoxCount? {
        guard
            let dictionary = value as? [String: Any],
            Set(dictionary.keys) == ["box_id", "display_name", "unopened", "count", "owed"],
            let boxId = dictionary["box_id"] as? String,
            let displayName = dictionary["display_name"] as? String,
            let unopened = count(dictionary["unopened"]),
            let count = count(dictionary["count"]),
            let owed = Self.count(dictionary["owed"])
        else { return nil }
        return BoxCount(
            boxId: boxId, displayName: displayName, unopened: unopened, count: count, owed: owed)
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
