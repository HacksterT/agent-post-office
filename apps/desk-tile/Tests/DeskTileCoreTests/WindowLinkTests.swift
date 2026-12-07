import Foundation
import Testing

@testable import DeskTileCore

@Suite struct WindowLinkTests {
    static let key = "Ab0_-xYz9Q"

    @Test(arguments: ["", "\n", "\r\n"])
    func aGoodLineGivesItsLink(_ ending: String) {
        let line = "Post office window: http://127.0.0.1:7312/?key=\(Self.key)" + ending
        let link = WindowLink.parse(line)
        #expect(link == URL(string: "http://127.0.0.1:7312/?key=\(Self.key)"))
    }

    @Test func theIPv6HostInBracketsParses() {
        let link = WindowLink.parse("Post office window: http://[::1]:7312/?key=\(Self.key)\n")
        #expect(link == URL(string: "http://[::1]:7312/?key=\(Self.key)"))
    }

    @Test func localhostParses() {
        let link = WindowLink.parse("Post office window: http://localhost:1/?key=k")
        #expect(link == URL(string: "http://localhost:1/?key=k"))
    }

    @Test(arguments: ["65535", "6100"])
    func portsUpTo65535Parse(_ port: String) {
        #expect(WindowLink.parse("Post office window: http://127.0.0.1:\(port)/?key=k") != nil)
    }

    @Test(arguments: [
        "",
        "junk",
        "INFO:     Uvicorn running on http://127.0.0.1:7312 (Press CTRL+C to quit)",
        "Post office window:",
        "Post office window: ",
    ])
    func junkGivesNil(_ line: String) {
        #expect(WindowLink.parse(line) == nil)
    }

    @Test(arguments: [
        "x Post office window: http://127.0.0.1:7312/?key=abc",
        " Post office window: http://127.0.0.1:7312/?key=abc",
        "Post office window: http://127.0.0.1:7312/?key=abc extra",
        "Post office window: http://127.0.0.1:7312/?key=abc#frag",
        "Post office window: http://127.0.0.1:7312/?key=abc\n\n",
        "Post office window: http://127.0.0.1:7312/?key=abc\r",
        "Post office window:  http://127.0.0.1:7312/?key=abc",
    ])
    func extraTextBeforeOrAfterGivesNil(_ line: String) {
        #expect(WindowLink.parse(line) == nil)
    }

    @Test(arguments: [
        "Post office window: http://192.168.1.5:7312/?key=abc",
        "Post office window: http://0.0.0.0:7312/?key=abc",
        "Post office window: http://example.com:7312/?key=abc",
        "Post office window: http://[::2]:7312/?key=abc",
        "Post office window: http://::1:7312/?key=abc",
        "Post office window: http://127.0.0.1.evil:7312/?key=abc",
        "Post office window: http://user@127.0.0.1:7312/?key=abc",
        "Post office window: https://127.0.0.1:7312/?key=abc",
    ])
    func aNonLoopbackHostGivesNil(_ line: String) {
        #expect(WindowLink.parse(line) == nil)
    }

    @Test(arguments: [
        "Post office window: http://127.0.0.1:7312/",
        "Post office window: http://127.0.0.1:7312/?key=",
        "Post office window: http://127.0.0.1:7312/?other=abc",
        "Post office window: http://127.0.0.1:7312/?key=abc&x=1",
        "Post office window: http://127.0.0.1:7312/?key=a+b",
        "Post office window: http://127.0.0.1:7312/?key=a b",
        "Post office window: http://127.0.0.1:7312/?key=a%20b",
    ])
    func aMissingOrBadKeyGivesNil(_ line: String) {
        #expect(WindowLink.parse(line) == nil)
    }

    @Test(arguments: ["0", "07312", "65536", "99999", "", "-1", "73a2", "123456"])
    func aBadPortGivesNil(_ port: String) {
        #expect(WindowLink.parse("Post office window: http://127.0.0.1:\(port)/?key=abc") == nil)
    }

    @Test func aMissingPortGivesNil() {
        #expect(WindowLink.parse("Post office window: http://127.0.0.1/?key=abc") == nil)
    }
}
