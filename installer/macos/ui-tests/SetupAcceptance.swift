import AppKit
import XCTest

@MainActor
final class SetupAcceptance: XCTestCase {
    func testInstallAndRemove() throws {
        continueAfterFailure = false
        let env = ProcessInfo.processInfo.environment
        let appURL = URL(fileURLWithPath: try XCTUnwrap(env["OCR_SETUP_APP"]))
        let scratch = try XCTUnwrap(env["OCR_SETUP_SCRATCH"])
        let output = URL(fileURLWithPath: try XCTUnwrap(env["OCR_SETUP_EVIDENCE"]))
        let verifier = try XCTUnwrap(env["OCR_SETUP_VERIFIER"])
        let version = try XCTUnwrap(env["OCR_SETUP_VERSION"])
        let files = FileManager.default
        let bin = "\(scratch)/bin"
        let tool = "\(scratch)/tools/pdomain-ocr-cli"
        let launcher = "\(bin)/pdomain-ocr"
        let settings = "\(scratch)/config/pdomain-ocr/update.toml"
        let models = "\(scratch)/hf/hub"
        let sentinel = "\(scratch)/keep.txt"
        let isolated = [
            "HOME": "\(scratch)/home",
            "PATH": "\(bin):/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin",
            "PD_OCR_INSTALL_PYTHON": "3.13",
            "PD_OCR_NO_UPDATE_CHECK": "1",
            "PD_SUITE_DATA_DIR": "\(scratch)/suite",
            "PDOMAIN_OCR_EXPECTED_TOOL_ENV": tool,
            "TMPDIR": "\(scratch)/tmp",
            "UV_CACHE_DIR": "\(scratch)/uv-cache",
            "UV_INSTALL_DIR": bin,
            "UV_NO_CONFIG": "1",
            "UV_NO_MODIFY_PATH": "1",
            "UV_PYTHON_INSTALL_DIR": "\(scratch)/python",
            "UV_TOOL_BIN_DIR": bin,
            "UV_TOOL_DIR": "\(scratch)/tools",
            "UV_UNMANAGED_INSTALL": bin,
            "XDG_CONFIG_HOME": "\(scratch)/config",
            "XDG_DATA_HOME": "\(scratch)/data",
            "XDG_CACHE_HOME": "\(scratch)/cache",
            "HF_HOME": "\(scratch)/hf",
            "HF_HUB_CACHE": models,
        ]
        try files.createDirectory(atPath: "\(scratch)/home", withIntermediateDirectories: true)
        try files.createDirectory(atPath: "\(scratch)/tmp", withIntermediateDirectories: true)
        try "keep me\n".write(toFile: sentinel, atomically: true, encoding: .utf8)
        XCTAssertTrue(NSRunningApplication.runningApplications(
            withBundleIdentifier: "org.pdomain.ocr-cli.installer"
        ).isEmpty, "Close any existing OCR CLI Setup window before testing.")

        let app = XCUIApplication(url: appURL)
        app.launchEnvironment = isolated
        var completed = false
        defer {
            if app.state == .runningForeground || app.state == .runningBackground {
                if !completed, app.windows.firstMatch.exists {
                    try? capture(app.windows.firstMatch, "failure", in: output)
                    try? saveLog(app.windows.firstMatch, "failure", in: output)
                }
                app.terminate()
            }
        }
        app.launch()

        let installWindow = app.windows["Install OCR CLI"]
        XCTAssertTrue(installWindow.waitForExistence(timeout: 25), "The runner did not expose the AppKit window.")
        let install = installWindow.buttons["Install"]
        try waitUntilEnabled(install, timeout: 90)
        XCTAssertTrue(install.isHittable)
        XCTAssertTrue(status(installWindow, startingWith: "Review the checks below").exists)
        let preDownload = installWindow.checkBoxes["Pre-download DocTR OCR and page layout model files"]
        let updates = installWindow.checkBoxes["Automatically check for updates"]
        XCTAssertEqual(try checkboxValue(preDownload), 1)
        XCTAssertEqual(try checkboxValue(updates), 0)
        try capture(installWindow, "01-install-options", in: output)

        preDownload.click()
        XCTAssertEqual(try checkboxValue(preDownload), 0)
        install.click()
        XCTAssertTrue(status(installWindow, startingWith: "Installing OCR CLI").waitForExistence(timeout: 300))
        XCTAssertFalse(installWindow.buttons["Uninstall…"].isEnabled)
        XCTAssertTrue(installWindow.progressIndicators.firstMatch.exists)
        try capture(installWindow, "02-installing", in: output)

        try waitUntilEnabled(installWindow.buttons["Copy Terminal Command"], timeout: 840)
        XCTAssertTrue(status(installWindow, startingWith: "OCR CLI is ready").exists)
        XCTAssertTrue(installWindow.buttons["Show in Finder"].isEnabled)
        try capture(installWindow, "03-ready", in: output)
        try saveLog(installWindow, "install", in: output)
        XCTAssertTrue(files.isExecutableFile(atPath: launcher))
        XCTAssertTrue(files.fileExists(atPath: "\(tool)/uv-receipt.toml"))
        XCTAssertEqual(try String(contentsOfFile: settings, encoding: .utf8), "auto_check = false\n")
        XCTAssertTrue(modelFolders(models).isEmpty, "Pre-download was off.")
        let installed = try runCommand(launcher, ["--version"], environment: isolated,
                                       output: output.appendingPathComponent("version.log"))
        XCTAssertEqual(installed.trimmingCharacters(in: .whitespacesAndNewlines), "pdomain-ocr \(version)")
        _ = try runCommand(launcher, ["--check-runtime"], environment: isolated,
                           output: output.appendingPathComponent("runtime.log"))
        _ = try runCommand("/bin/sh", [verifier, "ocr", launcher, output.appendingPathComponent("ocr").path],
                           environment: isolated, output: output.appendingPathComponent("first-ocr.log"))
        let downloaded = modelFolders(models)
        XCTAssertFalse(downloaded.isEmpty, "The first OCR run should fetch models into the test cache.")

        installWindow.buttons["Uninstall…"].click()
        let removalWindow = app.windows["Uninstall OCR CLI"]
        let remove = removalWindow.buttons["Uninstall OCR CLI"]
        try waitUntilEnabled(remove, timeout: 90)
        XCTAssertTrue(status(removalWindow, startingWith: "Review the paths below").exists)
        XCTAssertEqual(try checkboxValue(removalWindow.checkBoxes["Also clear OCR CLI update settings"]), 0)
        for label in ["Also remove the listed OCR and page layout model entries",
                      "Also remove the listed uv files", "Also remove the listed managed Python"] {
            let choice = removalWindow.checkBoxes[label]
            if choice.exists { XCTAssertEqual(try checkboxValue(choice), 0) }
        }
        try capture(removalWindow, "04-uninstall-preview", in: output)
        let preview = try saveLog(removalWindow, "uninstall-preview", in: output)
        for path in [tool, launcher, settings, models] { XCTAssertTrue(preview.contains(path), path) }
        removalWindow.buttons["Back to Install"].click()
        try waitUntilEnabled(install, timeout: 90)
        XCTAssertTrue(files.isExecutableFile(atPath: launcher), "Leaving the preview must preserve OCR CLI.")

        installWindow.buttons["Uninstall…"].click()
        try waitUntilEnabled(remove, timeout: 90)
        remove.click()
        let done = removalWindow.buttons["Done"]
        try waitUntilEnabled(done, timeout: 120)
        XCTAssertTrue(status(removalWindow, startingWith: "OCR CLI is absent").exists)
        try capture(removalWindow, "05-uninstall-complete", in: output)
        try saveLog(removalWindow, "uninstall", in: output)
        XCTAssertFalse(files.fileExists(atPath: launcher))
        XCTAssertFalse(files.fileExists(atPath: tool))
        XCTAssertEqual(try String(contentsOfFile: settings, encoding: .utf8), "auto_check = false\n")
        XCTAssertEqual(modelFolders(models), downloaded)
        XCTAssertEqual(try String(contentsOfFile: sentinel, encoding: .utf8), "keep me\n")
        done.click()
        XCTAssertTrue(app.wait(for: .notRunning, timeout: 10))
        completed = true
    }

    private func status(_ window: XCUIElement, startingWith text: String) -> XCUIElement {
        window.staticTexts.containing(NSPredicate(format: "label BEGINSWITH %@ OR value BEGINSWITH %@", text, text)).firstMatch
    }

    private func checkboxValue(_ checkbox: XCUIElement) throws -> Int {
        XCTAssertTrue(checkbox.exists)
        if let value = checkbox.value as? NSNumber { return value.intValue }
        return try XCTUnwrap(Int(checkbox.value as? String ?? ""), "Checkbox has no accessible on/off value.")
    }

    private func waitUntilEnabled(_ button: XCUIElement, timeout: TimeInterval) throws {
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "exists == 1 AND enabled == 1"), object: button)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: timeout), .completed, "Expected enabled button: \(button)")
    }

    private func capture(_ element: XCUIElement, _ name: String, in output: URL) throws {
        let screenshot = element.screenshot()
        let png = screenshot.pngRepresentation
        let image = try XCTUnwrap(NSBitmapImageRep(data: png))
        XCTAssertGreaterThan(image.pixelsWide, 0)
        XCTAssertGreaterThan(image.pixelsHigh, 0)
        try png.write(to: output.appendingPathComponent("\(name).png"), options: .atomic)
        let attachment = XCTAttachment(screenshot: screenshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @discardableResult
    private func saveLog(_ window: XCUIElement, _ name: String, in output: URL) throws -> String {
        let log = try XCTUnwrap(window.textViews.firstMatch.value as? String, "Setup log is not accessible.")
        try log.write(to: output.appendingPathComponent("\(name).log"), atomically: true, encoding: .utf8)
        return log
    }

    private func modelFolders(_ path: String) -> [String] {
        (try? FileManager.default.contentsOfDirectory(atPath: path))?
            .filter { $0.hasPrefix("models--") }.sorted() ?? []
    }

    private func runCommand(_ command: String, _ arguments: [String], environment: [String: String],
                            output: URL) throws -> String {
        XCTAssertTrue(FileManager.default.createFile(atPath: output.path, contents: nil))
        let stream = try FileHandle(forWritingTo: output)
        defer { try? stream.close() }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: command)
        process.arguments = arguments
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = stream
        process.standardError = stream
        try process.run()
        process.waitUntilExit()
        XCTAssertEqual(process.terminationStatus, 0, "Check \(output.path) for subprocess output.")
        return try String(contentsOf: output, encoding: .utf8)
    }
}
