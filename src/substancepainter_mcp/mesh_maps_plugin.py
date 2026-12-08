"""Painter menu and toolbar for the shared mesh-map exporter."""

from PySide6 import QtCore, QtGui, QtWidgets

import substance_painter.logging as sp_logging
import substance_painter.ui as sp_ui

from .mesh_export import export_project_textures_data


_ACTION = None
_TOOLBAR = None
_TITLE = "导出ATOM项目贴图"


def export_project_textures():
    _export_maps(export_project_textures_data, _TITLE)


def _export_maps(exporter, title):
    if _ACTION is not None:
        _ACTION.setEnabled(False)
    try:
        result = exporter(overwrite=True)
        output_dir = "\n".join(result["output_directories"])
        count = len(result["files"])
        if result["status"] == "Cancelled":
            QtWidgets.QMessageBox.warning(
                sp_ui.get_main_window(), title,
                "已取消导出，已写入 {} 张贴图。\n{}".format(count, output_dir))
            return
        message = "已导出 {} 张贴图。\n\n{}".format(count, output_dir)
        if result.get("skipped"):
            message += "\n\n已跳过：\n" + "\n".join(result["skipped"])
        warnings = []
        if result["missing"]:
            warnings.append("以下网格贴图未指定，已跳过：\n" + "\n".join(result["missing"]))
        if result["status"] != "Success":
            warnings.append(result["message"] or "Painter 返回了导出警告，请查看日志。")
        if warnings:
            message += "\n\n" + "\n\n".join(warnings)
            sp_logging.warning(message)
            QtWidgets.QMessageBox.warning(sp_ui.get_main_window(), title, message)
        else:
            sp_logging.info(message)
            QtWidgets.QMessageBox.information(sp_ui.get_main_window(), title, message)
    except Exception as exc:
        message = "{}失败：\n{}".format(title, exc)
        sp_logging.error(message)
        QtWidgets.QMessageBox.warning(sp_ui.get_main_window(), title, message)
    finally:
        if _ACTION is not None:
            _ACTION.setEnabled(True)


def start_plugin():
    global _ACTION, _TOOLBAR
    if _ACTION is not None:
        return
    _ACTION = QtGui.QAction(_TITLE, sp_ui.get_main_window())
    _ACTION.triggered.connect(export_project_textures)
    sp_ui.add_action(sp_ui.ApplicationMenu.File, _ACTION)
    _ACTION.setToolTip(
        "导出 _d、_m、_nor、_e、_01_mask、_02_mask；跳过无通道/纯黑，DCC 未匹配时使用 SP 默认导出目录")
    _TOOLBAR = sp_ui.add_toolbar("SP_Texture", "sp_mesh_maps_toolbar")
    _TOOLBAR.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
    _TOOLBAR.addAction(_ACTION)


def close_plugin():
    global _ACTION, _TOOLBAR
    if _TOOLBAR is not None:
        sp_ui.delete_ui_element(_TOOLBAR)
        _TOOLBAR = None
    if _ACTION is not None:
        sp_ui.delete_ui_element(_ACTION)
        _ACTION = None
