"""Remote provider settings, and the confirmation shown before any page is
sent to one."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from rewriteocr.engines.remote.engine import RemoteSelection
from rewriteocr.engines.remote.profiles import ProfileError
from rewriteocr.ui.state import ProjectContext


def confirm_egress(
    parent: QWidget, context: ProjectContext, selection: RemoteSelection, page_count: int
) -> bool:
    """Ask before a run sends pages to a provider, and record the answer in
    the project. Asked every run; the pipeline refuses a run with no record."""
    host = selection.validated_url().host
    provider = selection.provider
    pages = "1 scanned page" if page_count == 1 else f"{page_count} scanned pages"
    text = (
        f"{pages} of this document will be sent as images to:\n\n"
        f"    {provider.display_name}\n"
        f"    Host: {host}\n"
        f"    Model: {selection.model}\n\n"
        "They leave this computer and are handled under that service's terms."
        " Pages with a usable text layer are converted locally and are never sent."
    )
    if provider.data_policy_url:
        text += f"\n\nService terms: {provider.data_policy_url}"
    answer = QMessageBox.question(
        parent, "Send pages to a remote service?", text,
        QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
    )
    if answer != QMessageBox.Yes:
        return False
    context.db.grant_egress_consent(provider.id, host, selection.model)
    return True


class RemoteProvidersDialog(QDialog):
    def __init__(self, context: ProjectContext, parent=None) -> None:
        super().__init__(parent)
        self.context = context
        self.remotes = context.remotes
        self.setWindowTitle("Remote OCR providers")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "A remote provider reads scanned pages on someone else's computer,"
            " using your own account with that service. Nothing is sent until"
            " you choose a provider on the Extract tab and confirm."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.provider_combo = QComboBox()
        for provider in self.remotes.providers:
            self.provider_combo.addItem(provider.display_name, provider.id)
        form.addRow("Provider:", self.provider_combo)
        self.description_label = QLabel("")
        self.description_label.setWordWrap(True)
        form.addRow("", self.description_label)
        self.url_edit = QLineEdit()
        form.addRow("Base URL:", self.url_edit)
        self.lan_check = QCheckBox(
            "Allow unencrypted http to an address on my local network"
        )
        form.addRow("", self.lan_check)
        self.model_edit = QLineEdit()
        form.addRow("Model:", self.model_edit)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        form.addRow("API key:", self.key_edit)
        layout.addLayout(form)

        self.store_label = QLabel("")
        self.store_label.setWordWrap(True)
        layout.addWidget(self.store_label)
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        buttons = QHBoxLayout()
        self.save_btn = QPushButton("Save")
        self.remove_btn = QPushButton("Remove this provider")
        close_btn = QPushButton("Close")
        buttons.addWidget(self.save_btn)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        self.provider_combo.currentIndexChanged.connect(self._load)
        self.save_btn.clicked.connect(self._save)
        self.remove_btn.clicked.connect(self._remove)
        close_btn.clicked.connect(self.accept)
        if not self.remotes.secrets.persistent:
            self.store_label.setText(
                "No system credential store was found, so API keys are kept in"
                " memory only and must be entered again each time the app starts."
            )
        self._load()

    def _provider_id(self) -> str:
        return self.provider_combo.currentData()

    def _load(self) -> None:
        provider_id = self._provider_id()
        provider = next(p for p in self.remotes.providers if p.id == provider_id)
        profile = self.remotes.profile(provider_id)
        self.description_label.setText(provider.description)
        self.url_edit.setText(profile["base_url"])
        self.url_edit.setEnabled(provider.base_url_editable)
        self.lan_check.setChecked(profile["allow_lan"])
        self.lan_check.setVisible(provider.base_url_editable)
        self.model_edit.setText(profile["model"])
        self.key_edit.clear()
        has_key = self.remotes.has_key(provider_id)
        self.key_edit.setPlaceholderText(
            "A key is saved. Type a new one to replace it." if has_key
            else ("Optional for a server you run yourself" if provider.base_url_editable else "")
        )
        self.status_label.setText("")

    def _save(self) -> None:
        try:
            self.remotes.save(
                self._provider_id(),
                self.url_edit.text(),
                self.model_edit.text(),
                self.lan_check.isChecked(),
                self.key_edit.text() or None,
            )
        except ProfileError as exc:
            self.status_label.setText(str(exc))
            return
        self._load()
        usable = self.remotes.selection(self._provider_id()) is not None
        self.status_label.setText(
            "Saved. Choose this provider on the Extract tab to use it." if usable
            else "Saved, but an API key is still needed before it can be used."
        )
        self.context.model_status_changed.emit()

    def _remove(self) -> None:
        self.remotes.remove(self._provider_id())
        self._load()
        self.status_label.setText("Removed, including its saved key.")
        self.context.model_status_changed.emit()
