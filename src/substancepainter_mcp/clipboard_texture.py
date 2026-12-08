"""Paste a clipboard image into the current Painter project's Texture assets."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets

import substance_painter.project as project
import substance_painter.resource as resource
import substance_painter.ui as ui
import substance_painter.event as event


_ACTION = None
_TOOLBAR = None
_TITLE = "粘贴图片到项目"
_SOURCES = []
_LISTENING = False


def _clear_sources(_event=None):
    global _LISTENING
    while _SOURCES:
        _SOURCES.pop().cleanup()
    if _LISTENING:
        event.DISPATCHER.disconnect(event.ProjectSaved, _clear_sources)
        event.DISPATCHER.disconnect(event.ProjectClosed, _clear_sources)
        _LISTENING = False


def import_clipboard_texture():
    """Keep source PNGs until Painter has saved or closed the project."""
    global _LISTENING
    if not project.is_open():
        raise ValueError("请先打开一个 SP 项目。")

    clipboard = QtWidgets.QApplication.clipboard()
    image = clipboard.image()
    if image.isNull():
        raise ValueError("剪贴板中没有图片。请先复制图片内容或截图，再执行粘贴。")

    name = "Clipboard_Texture_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    directory = TemporaryDirectory(prefix="sp_clipboard_")
    try:
        path = Path(directory.name) / (name + ".png")
        if not image.save(str(path), "PNG"):
            raise RuntimeError("剪贴板图片转换为 PNG 失败。")
        imported = resource.import_project_resource(
            str(path), resource.Usage.TEXTURE, name=name
        )
    except Exception:
        directory.cleanup()
        raise

    _SOURCES.append(directory)
    if not _LISTENING:
        event.DISPATCHER.connect_strong(event.ProjectSaved, _clear_sources)
        event.DISPATCHER.connect_strong(event.ProjectClosed, _clear_sources)
        _LISTENING = True

    return imported


def paste_texture():
    if _ACTION is not None:
        _ACTION.setEnabled(False)
    try:
        import_clipboard_texture()
    except Exception as exc:
        QtWidgets.QMessageBox.warning(ui.get_main_window(), _TITLE, str(exc))
    finally:
        if _ACTION is not None:
            _ACTION.setEnabled(True)


def start_plugin():
    global _ACTION, _TOOLBAR
    if _ACTION is not None:
        return
    action_class = getattr(QtGui, "QAction", None) or QtWidgets.QAction
    _ACTION = action_class(_TITLE, ui.get_main_window())
    _ACTION.setObjectName("sp_clipboard_texture_action")
    _ACTION.setShortcut(QtGui.QKeySequence("Ctrl+Alt+V"))
    _ACTION.setShortcutContext(QtCore.Qt.ApplicationShortcut)
    _ACTION.triggered.connect(paste_texture)
    ui.add_action(ui.ApplicationMenu.Edit, _ACTION)
    _ACTION.setToolTip("将剪贴板图片作为 Texture 导入当前 Project（Ctrl+Alt+V）")
    _TOOLBAR = ui.add_toolbar("剪贴板贴图", "sp_clipboard_texture_toolbar")
    _TOOLBAR.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
    _TOOLBAR.addAction(_ACTION)


def close_plugin():
    global _ACTION, _TOOLBAR
    if _TOOLBAR is not None:
        ui.delete_ui_element(_TOOLBAR)
        _TOOLBAR = None
    if _ACTION is not None:
        ui.delete_ui_element(_ACTION)
        _ACTION = None
    if not project.is_open():
        _clear_sources()
