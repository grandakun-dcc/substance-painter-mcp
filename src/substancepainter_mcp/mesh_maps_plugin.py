"""Painter menu and toolbar for the shared mesh-map exporter."""

from PySide6 import QtCore, QtGui, QtWidgets

import substance_painter.logging as sp_logging
import substance_painter.ui as sp_ui

from .mesh_export import export_mesh_maps_data


_ACTION = None
_TOOLBAR = None
_TITLE = "导出网格贴图"


def export_mesh_maps():
    if _ACTION is not None:
        _ACTION.setEnabled(False)
    try:
        result = export_mesh_maps_data(overwrite=True)
        output_dir = "\n".join(result["output_directories"])
        count = len(result["files"])
        if result["status"] == "Cancelled":
            QtWidgets.QMessageBox.warning(
                sp_ui.get_main_window(), _TITLE,
                "已取消导出，已写入 {} 张贴图。\n{}".format(count, output_dir))
            return
        message = "已导出 {} 张网格贴图。\n\n{}".format(count, output_dir)
        warnings = []
        if result["missing"]:
            warnings.append("以下网格贴图未指定，已跳过：\n" + "\n".join(result["missing"]))
        if result["status"] != "Success":
            warnings.append(result["message"] or "Painter 返回了导出警告，请查看日志。")
        if warnings:
            message += "\n\n" + "\n\n".join(warnings)
            sp_logging.warning(message)
            QtWidgets.QMessageBox.warning(sp_ui.get_main_window(), _TITLE, message)
        else:
            sp_logging.info(message)
            QtWidgets.QMessageBox.information(sp_ui.get_main_window(), _TITLE, message)
    except Exception as exc:
        message = "网格贴图导出失败：\n{}".format(exc)
        sp_logging.error(message)
        QtWidgets.QMessageBox.warning(sp_ui.get_main_window(), _TITLE, message)
    finally:
        if _ACTION is not None:
            _ACTION.setEnabled(True)


def start_plugin():
    global _ACTION, _TOOLBAR
    if _ACTION is not None:
        return
    _ACTION = QtGui.QAction("一键导出网格贴图", sp_ui.get_main_window())
    _ACTION.triggered.connect(export_mesh_maps)
    sp_ui.add_action(sp_ui.ApplicationMenu.File, _ACTION)
    _ACTION.setToolTip("导出 Normal、AO、Curvature；优先 DCC 贴图归档目录，未配置时使用 SP_Texture")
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
