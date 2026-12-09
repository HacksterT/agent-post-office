import Foundation
import Testing

@testable import DeskTileCore

/// Serialized: each case blocks threads on a child process, and running them
/// all beside GlanceRunnerTests can use up the dispatch threads the output
/// readers need.
@Suite(.serialized) struct HomeLookupTests {
    @Test func aStubAskedForHomeGivesItsPath() throws {
        let stub = try Stub(
            #"[ "$1" = home ] && [ $# -eq 1 ] || exit 3"# + "\n" + "printf '/x/data\\n'")
        defer { stub.remove() }
        #expect(HomeLookup.run(binary: stub.path) == "/x/data")
    }

    @Test(arguments: [
        "printf '/x/data\\n'; exit 1",
        "exit 0",
        "printf '\\n'",
        "printf 'x/data\\n'",
        "printf '/x/data\\n/y/data\\n'",
        "printf '/x/data\\n\\n'",
        "kill -9 $$",
    ])
    func otherEndingsGiveNoHome(_ body: String) throws {
        let stub = try Stub(body)
        defer { stub.remove() }
        #expect(HomeLookup.run(binary: stub.path) == nil)
    }

    @Test func aRunPastTheTimeLimitGivesNoHome() throws {
        let stub = try Stub("exec sleep 30")
        defer { stub.remove() }
        let started = Date()
        #expect(HomeLookup.run(binary: stub.path, timeLimit: 0.5) == nil)
        #expect(Date().timeIntervalSince(started) < 5)
    }

    @Test func aMissingBinaryGivesNoHome() {
        #expect(HomeLookup.run(binary: "/nonexistent/desk-tile-test/postoffice") == nil)
    }

    @Test func aPathWithoutANewlineCounts() {
        #expect(HomeLookup.path(exitStatus: 0, stdout: Data("/x/data".utf8)) == "/x/data")
    }

    @Test func aNulInThePathGivesNoHome() {
        #expect(HomeLookup.path(exitStatus: 0, stdout: Data("/x/da\0ta\n".utf8)) == nil)
    }
}
