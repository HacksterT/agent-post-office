import Testing

@testable import DeskTileCore

@Suite struct PathTests {
    @Test func postofficeBinWins() {
        let paths = TilePaths(environment: ["HOME": "/h", "POSTOFFICE_BIN": "/opt/po"])
        #expect(paths.glanceBinary == "/opt/po")
    }

    @Test func unsetOrEmptyBinGivesTheLocalBin() {
        #expect(TilePaths(environment: ["HOME": "/h"]).glanceBinary == "/h/.local/bin/postoffice")
        #expect(
            TilePaths(environment: ["HOME": "/h", "POSTOFFICE_BIN": ""]).glanceBinary
                == "/h/.local/bin/postoffice")
    }

    @Test func postofficeHomeWins() {
        let paths = TilePaths(environment: ["HOME": "/h", "POSTOFFICE_HOME": "/data/po"])
        #expect(paths.dataHome == "/data/po")
    }

    @Test func unsetOrEmptyHomeGivesPostOfficeInHome() {
        #expect(TilePaths(environment: ["HOME": "/h"]).dataHome == "/h/PostOffice")
        #expect(
            TilePaths(environment: ["HOME": "/h", "POSTOFFICE_HOME": ""]).dataHome
                == "/h/PostOffice")
    }
}

@Suite struct RelevanceTests {
    @Test(arguments: ["/h/PostOffice/postoffice.db", "/h/PostOffice/postoffice.db-wal"])
    func theStoreAndItsLogCount(_ path: String) {
        #expect(isRelevantChange(path: path, dataHome: "/h/PostOffice"))
        #expect(isRelevantChange(path: path, dataHome: "/h/PostOffice/"))
    }

    @Test(arguments: [
        "/h/PostOffice/postoffice.db-shm",
        "/h/PostOffice/blobs/x",
        "/h/PostOffice/blobs/postoffice.db",
        "/h/PostOffice/postal-rules.md",
        "/h/PostOffice",
        "/h/Other/postoffice.db",
        "/h/postoffice.db",
    ])
    func everythingElseIsIgnored(_ path: String) {
        #expect(!isRelevantChange(path: path, dataHome: "/h/PostOffice"))
    }
}
