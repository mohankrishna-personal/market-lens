import AppKit

/// Shown in the main window while the backend starts, and when it fails to.
final class StartupView: NSView {
    private let spinner = NSProgressIndicator()
    private let titleLabel = NSTextField(labelWithString: "Starting Market Lens…")
    private let detailLabel = NSTextField(wrappingLabelWithString: "")
    private let logLabel = NSTextField(wrappingLabelWithString: "")
    private let retryButton = NSButton(title: "Retry", target: nil, action: nil)
    private let logButton = NSButton(title: "Show Log", target: nil, action: nil)
    private let quitButton = NSButton(title: "Quit", target: nil, action: nil)
    private let buttonRow = NSStackView()

    var onRetry: (() -> Void)?
    var onQuit: (() -> Void)?
    private var logURL: URL?

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        build()
    }

    required init?(coder: NSCoder) {
        super.init(coder: coder)
        build()
    }

    private func build() {
        autoresizingMask = [.width, .height]

        spinner.style = .spinning
        spinner.controlSize = .regular
        spinner.isIndeterminate = true

        titleLabel.font = NSFont.systemFont(ofSize: 20, weight: .semibold)
        titleLabel.alignment = .center

        detailLabel.font = NSFont.systemFont(ofSize: 13)
        detailLabel.textColor = .secondaryLabelColor
        detailLabel.alignment = .center
        detailLabel.isSelectable = true
        detailLabel.preferredMaxLayoutWidth = 560

        logLabel.font = NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        logLabel.textColor = .tertiaryLabelColor
        logLabel.alignment = .center
        logLabel.isSelectable = true
        logLabel.preferredMaxLayoutWidth = 560

        retryButton.target = self
        retryButton.action = #selector(retryClicked)
        retryButton.keyEquivalent = "\r"
        retryButton.bezelStyle = .rounded
        logButton.target = self
        logButton.action = #selector(logClicked)
        logButton.bezelStyle = .rounded
        quitButton.target = self
        quitButton.action = #selector(quitClicked)
        quitButton.bezelStyle = .rounded

        buttonRow.orientation = .horizontal
        buttonRow.spacing = 12
        buttonRow.addArrangedSubview(quitButton)
        buttonRow.addArrangedSubview(logButton)
        buttonRow.addArrangedSubview(retryButton)

        let stack = NSStackView(views: [spinner, titleLabel, detailLabel, logLabel, buttonRow])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.setCustomSpacing(20, after: logLabel)
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualToConstant: 600),
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: leadingAnchor, constant: 40),
            trailingAnchor.constraint(greaterThanOrEqualTo: stack.trailingAnchor, constant: 40),
        ])
        showStarting()
    }

    func showStarting() {
        titleLabel.stringValue = "Starting Market Lens…"
        detailLabel.stringValue = "Preparing your local data engine. Nothing leaves this Mac."
        logLabel.isHidden = true
        buttonRow.isHidden = true
        spinner.isHidden = false
        spinner.startAnimation(nil)
    }

    func showError(_ message: String, logURL: URL) {
        self.logURL = logURL
        spinner.stopAnimation(nil)
        spinner.isHidden = true
        titleLabel.stringValue = "Market Lens could not start"
        detailLabel.stringValue = message
        logLabel.stringValue = "Details are in the log:\n\(logURL.path)"
        logLabel.isHidden = false
        buttonRow.isHidden = false
        window?.makeFirstResponder(retryButton)
    }

    @objc private func retryClicked() { onRetry?() }
    @objc private func quitClicked() { onQuit?() }

    @objc private func logClicked() {
        guard let logURL = logURL else { return }
        if FileManager.default.fileExists(atPath: logURL.path) {
            NSWorkspace.shared.activateFileViewerSelecting([logURL])
        } else {
            NSWorkspace.shared.open(logURL.deletingLastPathComponent())
        }
    }
}
