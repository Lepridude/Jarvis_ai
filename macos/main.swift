import AppKit
import Darwin

// Keep the interpreter, Qt and the web UI in the same checkout as the files
// being edited. Never resolve .venv/bin/python to its base interpreter.
let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
let python = root.appendingPathComponent(".venv/bin/python").path
let smokeTest = CommandLine.arguments.contains("--smoke-test")

func fail(_ reason: String) -> Never {
    let details = reason + "\n\nОткройте каталог проекта в Терминале и выполните\npython3.12 install.py --xcode\n\n" + root.path
    FileHandle.standardError.write(Data((details + "\n").utf8))
    if !smokeTest {
        let alert = NSAlert()
        alert.messageText = "Не удалось запустить Jarvis AI"
        alert.informativeText = details
        alert.runModal()
    }
    exit(EXIT_FAILURE)
}

let files = FileManager.default
guard files.changeCurrentDirectoryPath(root.path),
      files.fileExists(atPath: "jarvis/__main__.py"),
      files.fileExists(atPath: "jarvis/static/index.html") else {
    fail("Исходники не найдены. После перемещения проекта соберите его заново.")
}
guard files.isExecutableFile(atPath: python) else {
    fail("В этом проекте ещё нет окружения Python.")
}

// Replace the launcher so Stop in Xcode also stops the server and Qt.
// Only the explicit smoke test can select a different entry point.
let entry = smokeTest
    ? ["-c", "import runpy; runpy.run_path('tests/xcode_smoke.py', run_name='__main__')"]
    : ["-m", "jarvis", "--desktop"]
let arguments = [python, "-E", "-s", "-u"] + entry
var argv: [UnsafeMutablePointer<CChar>?] = arguments.map { strdup($0) } + [nil]
execv(python, &argv)
fail("Ошибка запуска Python — " + String(cString: strerror(errno)))
