import Foundation

/// Asks `<binary> home` where the data home is, so the tile follows the post
/// office's own rule (`config.data_home()`) and never guesses a path.
public enum HomeLookup {
    /// Runs the binary with the one argument `home` under GlanceRunner's rules
    /// (no shell, this process's environment, stdin closed, the time limit
    /// and the capped capture). A binary that can't start, ends by a signal
    /// or runs past the time limit gives nil, as does any output `path`
    /// refuses. Blocks.
    public static func run(binary: String, timeLimit: Double = GlanceRunner.timeLimit) -> String? {
        guard
            let finished = GlanceRunner.run(
                binary: binary, argument: "home", timeLimit: timeLimit)
        else { return nil }
        return path(exitStatus: finished.exitStatus, stdout: finished.stdout)
    }

    /// Exit 0 with stdout that, minus one trailing newline, is a non-empty
    /// absolute path in UTF-8 with no newline or NUL gives that path;
    /// anything else gives nil.
    public static func path(exitStatus: Int32, stdout: Data) -> String? {
        guard exitStatus == 0 else { return nil }
        var bytes = stdout
        if bytes.last == UInt8(ascii: "\n") { bytes.removeLast() }
        guard bytes.first == UInt8(ascii: "/"),
            !bytes.contains(UInt8(ascii: "\n")), !bytes.contains(0)
        else { return nil }
        return String(data: bytes, encoding: .utf8)
    }

    /// Runs the lookup off the main thread and hands the path, or nil, to the
    /// main thread.
    public static func runInBackground(
        binary: String, completion: @escaping @MainActor @Sendable (String?) -> Void
    ) {
        GlanceRunner.inBackground({ run(binary: binary) }, completion: completion)
    }
}
