import Foundation

/// The window's start-up line, `Post office window: http://<host>:<port>/?key=<key>`.
public enum WindowLink {
    static let prefix = "Post office window: "
    static var pattern: Regex<(Substring, Substring)> {
        #/http://(?:127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})/\?key=[A-Za-z0-9_-]+/#
    }

    /// The link from exactly one start-up line, with one trailing `\n` or
    /// `\r\n` allowed: the host `127.0.0.1`, `localhost` or `[::1]`, a port
    /// from 1 to 65535 with no leading zero and a key of `[A-Za-z0-9_-]`.
    /// Anything else gives nil.
    public static func parse(_ line: String) -> URL? {
        var text = Substring(line)
        // Swift reads `\r\n` as one Character, so one dropLast removes either ending.
        if let last = text.last, last == "\n" || last == "\r\n" { text = text.dropLast() }
        guard text.hasPrefix(prefix) else { return nil }
        let link = text.dropFirst(prefix.count)
        guard
            let match = link.wholeMatch(of: pattern),
            let port = Int(match.1), port <= 65535
        else { return nil }
        return URL(string: String(link))
    }
}
