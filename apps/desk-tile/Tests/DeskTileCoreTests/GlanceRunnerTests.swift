import Foundation
import Testing

@testable import DeskTileCore

/// A shell script named `postoffice` in a new temporary folder.
struct Stub {
    let folder = FileManager.default.temporaryDirectory
        .appendingPathComponent("desk-tile-\(UUID().uuidString)")
    let path: String

    init(_ body: String, executable: Bool = true) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let script = folder.appendingPathComponent("postoffice")
        try ("#!/bin/sh\n" + body + "\n").write(to: script, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes(
            [.posixPermissions: executable ? 0o755 : 0o644], ofItemAtPath: script.path)
        path = script.path
    }

    func remove() { try? FileManager.default.removeItem(at: folder) }
}

@Suite struct GlanceRunnerTests {
    @Test func aGoodStubGivesItsCounts() throws {
        let stub = try Stub(
            #"[ "$1" = glance ] && [ $# -eq 1 ] || exit 3"# + "\n"
                + #"printf '{"in_line": 2, "flagged": 0, "to_sign": 150, "owed": 0, "to_answer": 0, "boxes": []}\n'"#)
        defer { stub.remove() }
        let outcome = GlanceRunner.run(binary: stub.path)
        #expect(outcome == .counts(Counts(inLine: 2, flagged: 0, toSign: 150)))
        #expect(DisplayState(outcome).status == nil)
    }

    @Test func noStoreExitOneSaysNoPostOffice() throws {
        let stub = try Stub(
            #"echo "postoffice: no post office store at $HOME/PostOffice" >&2; exit 1"#)
        defer { stub.remove() }
        let outcome = GlanceRunner.run(binary: stub.path)
        #expect(outcome == .noStore)
        #expect(DisplayState(outcome).status == "No post office")
    }

    @Test(arguments: [
        #"echo "postoffice: something else" >&2; exit 1"#,
        #"printf '{"in_line": 2, "flagged": 0, "to_sign": 1, "owed": 0, "to_answer": 0, "boxes": []}\n'; exit 2"#,
        #"echo "not json""#,
        "kill -9 $$",
    ])
    func otherEndingsCantRead(_ body: String) throws {
        let stub = try Stub(body)
        defer { stub.remove() }
        let outcome = GlanceRunner.run(binary: stub.path)
        #expect(outcome == .failure)
        #expect(DisplayState(outcome).status == "Can't read the post office")
    }

    @Test func aMissingBinaryCantRead() {
        let outcome = GlanceRunner.run(binary: "/nonexistent/desk-tile-test/postoffice")
        #expect(outcome == .failure)
        #expect(DisplayState(outcome).status == "Can't read the post office")
    }

    @Test func aBinaryThatIsNotExecutableCantRead() throws {
        let stub = try Stub("exit 0", executable: false)
        defer { stub.remove() }
        #expect(GlanceRunner.run(binary: stub.path) == .failure)
    }

    @Test func aRunPastTheTimeLimitIsTerminatedAndCantRead() throws {
        let stub = try Stub("exec sleep 30")
        defer { stub.remove() }
        let started = Date()
        let outcome = GlanceRunner.run(binary: stub.path, timeLimit: 0.5)
        #expect(outcome == .failure)
        #expect(DisplayState(outcome).status == "Can't read the post office")
        #expect(Date().timeIntervalSince(started) < 5)
    }

    @Test func onlyTheFirst4KiBOfOutputIsKept() throws {
        // Valid JSON after 5000 spaces: only a reader that kept it all would parse it.
        let stub = try Stub(
            #"printf '%5000s' ''; "#
                + #"printf '{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}'"#)
        defer { stub.remove() }
        #expect(GlanceRunner.run(binary: stub.path, timeLimit: 5) == .failure)
    }

    @Test func manyBytesOfOutputStillEnd() throws {
        let stub = try Stub("yes x | head -c 1000000")
        defer { stub.remove() }
        #expect(GlanceRunner.run(binary: stub.path, timeLimit: 5) == .failure)
    }

    @Test func theEnvironmentPassesThrough() throws {
        setenv("DESK_TILE_TEST_MARK", "passed", 1)
        let stub = try Stub(
            #"[ "$DESK_TILE_TEST_MARK" = passed ] || exit 3"# + "\n"
                + #"printf '{"in_line": 0, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0, "boxes": []}'"#)
        defer { stub.remove() }
        let outcome = GlanceRunner.run(binary: stub.path)
        #expect(outcome == .counts(Counts(inLine: 0, flagged: 0, toSign: 0)))
    }
}
