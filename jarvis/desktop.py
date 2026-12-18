"""One private Qt window. The application owns the loopback server lifetime."""

from threading import Thread

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEnginePermission,
    QWebEngineProfile,
    QWebEngineSettings,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMessageBox


class Page(QWebEnginePage):
    def __init__(self, view, url):
        # A profile with no name uses only memory, including cookies and permissions.
        profile = QWebEngineProfile(QApplication.instance())
        super().__init__(profile, view)
        self.start_url = QUrl(url)
        self.permissionRequested.connect(self.request_access)
        self.settings().setAttribute(
            QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
        )

    def acceptNavigationRequest(self, url, kind, is_main_frame):
        return is_main_frame and url == self.start_url

    def request_access(self, permission):
        kinds = QWebEnginePermission.PermissionType
        questions = {
            kinds.MediaAudioCapture: "Разрешить Джарвису доступ к микрофону для локального распознавания речи?",
            kinds.Geolocation: "Определить местоположение устройства? Джарвис округлит координаты до сотых долей градуса и запросит погоду у Open-Meteo.",
        }
        origin = permission.origin()
        question = questions.get(permission.permissionType())
        if (
            question
            and origin.scheme() == "http"
            and origin.host() == "127.0.0.1"
            and origin.port() == self.start_url.port()
        ):
            prompt = QMessageBox(self.parent())
            prompt.setWindowTitle("Доступ к устройству")
            prompt.setText(question)
            allow = prompt.addButton("Разрешить", QMessageBox.ButtonRole.AcceptRole)
            deny = prompt.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(deny)
            prompt.exec()
            if prompt.clickedButton() == allow:
                permission.grant()
                return
        permission.deny()


def run(server, icon):
    app = QApplication(["jarvis-ai"])
    app.setApplicationName("Jarvis AI")
    app.setDesktopFileName("jarvis-ai")
    app.setWindowIcon(QIcon(str(icon)))
    from .review import Review

    view = QWebEngineView()
    server.review = Review(view)
    view.resize(1180, 780)
    view.setMinimumSize(380, 540)
    view.setWindowTitle("Джарвис · Jarvis AI")
    view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
    page = Page(view, "http://" + server.host + server.entry)
    view.setPage(page)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        view.load(page.start_url)
        view.show()
        return app.exec()
    finally:
        server.jobs.stop_all()
        server.shutdown()
        worker.join()
        view.close()
        view.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
