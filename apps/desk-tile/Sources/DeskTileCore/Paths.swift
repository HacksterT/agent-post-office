import Foundation

/// Where the postoffice binary is, from an environment. The data home is not
/// worked out here: `HomeLookup` asks the binary's `postoffice home`.
public struct TilePaths: Equatable, Sendable {
    public let glanceBinary: String

    /// `$POSTOFFICE_BIN`, else `<HOME>/.local/bin/postoffice`. An empty value
    /// counts as unset.
    public init(environment: [String: String]) {
        let home = nonEmpty(environment["HOME"]) ?? NSHomeDirectory()
        glanceBinary =
            nonEmpty(environment["POSTOFFICE_BIN"])
            ?? (home as NSString).appendingPathComponent(".local/bin/postoffice")
    }
}

private func nonEmpty(_ value: String?) -> String? {
    guard let value, !value.isEmpty else { return nil }
    return value
}

/// True only for the data home's `postoffice.db` and `postoffice.db-wal`.
/// `postoffice.db-shm` is left out: a read-only glance can touch it, so
/// counting it would let each glance run trigger the next.
public func isRelevantChange(path: String, dataHome: String) -> Bool {
    let changed = URL(fileURLWithPath: path).standardizedFileURL
    let home = URL(fileURLWithPath: dataHome, isDirectory: true).standardizedFileURL
    return changed.deletingLastPathComponent().path == home.path
        && ["postoffice.db", "postoffice.db-wal"].contains(changed.lastPathComponent)
}
