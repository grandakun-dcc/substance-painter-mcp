"""Standalone ATOM texture exporter for Substance 3D Painter."""


import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _settings_paths():
    explicit = os.environ.get("PAINTER_DCC_SETTINGS")
    if explicit:
        path = Path(os.path.expandvars(explicit)).expanduser()
        if not path.is_file():
            raise RuntimeError("PAINTER_DCC_SETTINGS 指定的 Maya Flow 设置文件不存在：{}".format(path))
        return [path]
    module_paths = [os.environ.get("MAYA_MODULE_PATH", "")]
    if sys.platform == "win32":
        import winreg

        for hive, key in ((winreg.HKEY_CURRENT_USER, "Environment"),
                          (winreg.HKEY_LOCAL_MACHINE,
                           r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(hive, key) as registry:
                    module_paths.append(winreg.QueryValueEx(registry, "MAYA_MODULE_PATH")[0])
            except FileNotFoundError:
                pass
    return list(dict.fromkeys(
        path for value in module_paths for module in value.split(os.pathsep) if module
        for path in [Path(os.path.expandvars(module)) / "scripts/jn_settings.json"]
        if path.is_file()))


def _settings(project):
    candidates = []
    for path in _settings_paths():
        try:
            config = json.loads(path.read_text("utf-8-sig"))
            root = Path(os.path.expandvars(config["ArtRawProjectPath"])).resolve()
            parser = Path(os.path.expandvars(config["UnityProjectPath"])).resolve()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RuntimeError("无法读取 Maya Flow 归档设置 {}：{}".format(path, exc)) from exc
        candidate = (root, parser)
        if candidate not in candidates:
            candidates.append(candidate)
    matching = [item for item in candidates if project.is_relative_to(item[0])]
    if matching:
        candidates = matching
    if len(candidates) > 1:
        raise RuntimeError("发现多个 Maya Flow 归档配置，请用 PAINTER_DCC_SETTINGS 指定当前项目。")
    if not candidates:
        return None
    root, parser = candidates[0]
    if not root.is_dir() or not (parser / "RepoDescriptionParser.exe").is_file():
        raise RuntimeError("Maya Flow 归档根目录或 RepoDescriptionParser.exe 不存在，请检查归档设置。")
    return root, parser


def _parse(names, root, parser):
    # The executable uses ParseInputs/ParseResults beside itself. Isolate each call
    # while keeping unityProjectPath pointed at the authoritative external rules.
    with tempfile.TemporaryDirectory(prefix="sp_mesh_maps_dcc_") as directory:
        work = Path(directory)
        executable = work / "RepoDescriptionParser.exe"
        shutil.copy2(parser / executable.name, executable)
        for library in parser.glob("*.dll"):
            shutil.copy2(library, work / library.name)
        inputs = {"fileName": list(dict.fromkeys(names)), "repoRoot": root.as_posix(),
                  "platform": "Maya", "unityProjectPath": parser.as_posix()}
        (work / "ParseInputs").write_text(json.dumps(inputs, ensure_ascii=False), "utf-8")
        try:
            completed = subprocess.run(
                [str(executable)], cwd=work, capture_output=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if completed.returncode:
                raise ValueError("进程退出码 {}".format(completed.returncode))
            result = json.loads((work / "ParseResults").read_text("utf-8-sig"))
            if not isinstance(result, dict) or not isinstance(result.get("Results"), dict):
                raise ValueError("缺少 Results")
            if result.get("Errors"):
                raise ValueError("；".join(str(error) for error in result["Errors"]))
            return result["Results"]
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError("DCC 归档规则查询失败：{}".format(exc)) from exc


def _directory(result, filename, root, expected):
    if result is None:
        return None
    try:
        value = result["DirectoryPath"]
        for key, choices in result.get("DelayedCapture", {}).items():
            if len(choices) != 1:
                raise ValueError("{} 有多个归档候选：{}".format(key, choices))
            value = value.replace("${" + key + "}", choices[0])
        if "${" in value:
            raise ValueError("归档路径仍含未解析变量")
        path = Path(value.replace("\\", "/")).resolve()
        if not path.is_relative_to(root) or path.name.casefold() != expected.casefold():
            raise ValueError("规则返回了归档根目录以外或非 {} 的目录：{}".format(expected, path))
        return path
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("材质归档校验失败 {}：{}".format(filename, exc)) from exc


def resolve_archives(project, materials, allow_missing=False):
    """Return per-material destinations, or None when Maya Flow is not configured.

    materials maps each exact Texture Set name to its planned TGA filenames.
    The .fbx lookup is the same name-based contract used by xiaota's exporter.
    Direct texture/material rules, when present, must agree with that asset.
    """
    settings = _settings(Path(project).resolve())
    if settings is None:
        return None
    root, parser = settings
    queries = [filename for name, files in materials.items()
               for filename in [name + ".fbx", name + ".material", *files]]
    results = _parse(queries, root, parser)
    archives = {}
    for name, files in materials.items():
        model = _directory(results.get(name + ".fbx"), name, root, "Link_FBX")
        material = _directory(results.get(name + ".material"), name, root, "Link_Material")
        if model is None and material is None:
            if allow_missing:
                continue
            raise RuntimeError("材质归档校验失败：纹理集 {} 未匹配到 DCC 归档规则，请检查材质名称。".format(name))
        textures = [_directory(results.get(filename), filename, root, "Link_Texture")
                    for filename in files]
        textures = list(dict.fromkeys(path for path in textures if path is not None))
        parents = {path.parent for path in [model, material, *textures] if path is not None}
        if len(parents) != 1:
            raise RuntimeError("材质归档校验失败：{} 的材质、模型与贴图指向不同资产目录：{}"
                               .format(name, "；".join(sorted(str(path) for path in parents))))
        base = parents.pop()
        archives[name] = {
            "texture_set": name, "output_directory": str(textures[0] if textures else base / "Link_Texture"),
            "material_directory": str(material or base / "Link_Material"), "path_source": "dcc",
        }
    return archives or None

from pathlib import Path
from copy import deepcopy
import re
import shutil
import struct
from tempfile import TemporaryDirectory

import substance_painter.export as sp_export
import substance_painter.project as sp_project
import substance_painter.textureset as sp_textureset



_MAPS = (
    ("Normal", sp_textureset.MeshMapUsage.Normal, "normal_base", "RGB"),
    ("AO", sp_textureset.MeshMapUsage.AO, "ambient_occlusion", "L"),
    ("Curvature", sp_textureset.MeshMapUsage.Curvature, "curvature", "L"),
)


def _filename_part(value):
    return re.sub(r'[<>:"/\\|?*$\x00-\x1f]', "_", value).strip(" .") or "Unnamed"


def _project_maps():
    """ATOM channel packing, embedded so no external .spexp is required."""
    def channel(dest, source, component, kind="documentMap"):
        return {"destChannel": dest, "srcChannel": component,
                "srcMapType": kind, "srcMapName": source}

    def output(suffix, channels):
        return {"fileName": "$textureSet_" + suffix, "channels": channels,
                "parameters": {"bitDepth": "8", "dithering": False, "fileFormat": "tga"}}

    maps = [
        output("d", [channel(dest, "baseColor", dest) for dest in "RGB"]
               + [channel("A", "opacity", "L")]),
        output("m", [channel("R", "metallic", "L"),
                     channel("G", "black", "R", "defaultMap"),
                     channel("B", "black", "R", "defaultMap")]),
        output("nor", [channel("R", "Normal_OpenGL", "R", "virtualMap"),
                       channel("G", "Normal_OpenGL", "G", "virtualMap"),
                       channel("B", "ambient_occlusion", "L", "meshMap"),
                       channel("A", "roughness", "L")]),
        output("e", [channel(dest, "emissive", dest) for dest in "RGB"]),
    ]
    for suffix, first in (("01_mask", 1), ("02_mask", 5)):
        maps.append(output(suffix, [channel(dest, "user" + str(first + index), component)
                                   for index, (dest, component) in enumerate(zip("RGBA", "RGBL"))]))
    return maps


def _has_source(channel, stack, texture_set):
    kind, name = channel["srcMapType"], channel["srcMapName"]
    if kind == "defaultMap":
        return False
    if kind == "documentMap":
        names = {"baseColor": "BaseColor", "opacity": "Opacity", "metallic": "Metallic",
                 "roughness": "Roughness", "emissive": "Emissive", "normal": "Normal"}
        enum_name = "User" + name[4:] if name.startswith("user") else names.get(name)
        channel_type = getattr(sp_textureset.ChannelType, enum_name, None) if enum_name else None
        return channel_type is None or stack.has_channel(channel_type)
    if kind == "meshMap" and name == "ambient_occlusion":
        return texture_set.get_mesh_map_resource(sp_textureset.MeshMapUsage.AO) is not None
    if kind == "virtualMap" and name.startswith("Normal_"):
        return (stack.has_channel(sp_textureset.ChannelType.Normal)
                or stack.has_channel(sp_textureset.ChannelType.Height)
                or texture_set.get_mesh_map_resource(sp_textureset.MeshMapUsage.Normal) is not None)
    return True


def build_export_config(map_kind="mesh"):
    """Read the current project and prepare an export without changing it."""
    if not sp_project.is_open():
        raise RuntimeError("请先打开一个 Substance 3D Painter 工程。")
    if sp_project.is_busy():
        raise RuntimeError("Painter 正在处理任务，请完成烘焙或其他操作后再导出。")
    project_file = sp_project.file_path()
    if not project_file and map_kind == "mesh":
        raise RuntimeError("请先保存当前工程为 .spp 文件，以确定导出目录。")
    if map_kind not in ("mesh", "project"):
        raise ValueError("未知的贴图导出类型：{}".format(map_kind))
    templates = _project_maps() if map_kind == "project" else None

    output_dir = (Path(sp_export.get_default_export_path()) if templates
                  else Path(project_file).parent.parent / "SP_Texture")
    config = {
        "exportPath": output_dir.as_posix(),
        "exportShaderParams": False,
        "exportPresets": [],
        "exportList": [],
        "exportParameters": [{
            "parameters": {
                "fileFormat": "tga",
                "bitDepth": "8",
                "dithering": False,
                "paddingAlgorithm": "infinite" if templates else "passthrough",
                "dilationDistance": 0,
            }
        }],
    }
    missing = []
    names = set()
    for index, texture_set in enumerate(sp_textureset.all_texture_sets()):
        texture_name = texture_set.name
        prefix = _filename_part(texture_name)
        if prefix != texture_name or not texture_name.isascii():
            raise RuntimeError("材质归档校验失败：纹理集名称包含非法字符：{}。请修正材质名称后导出。"
                               .format(texture_name))
        tile_suffix = "_$udim" if texture_set.has_uv_tiles() else ""
        maps = []
        if templates:
            stacks = texture_set.all_stacks()
            if not stacks:
                missing.append("{}：没有图层堆栈".format(texture_name))
                continue
            stack = stacks[0]
            for template in templates:
                entry = deepcopy(template)
                is_diffuse = entry["fileName"].endswith("_d")
                if is_diffuse and not stack.has_channel(sp_textureset.ChannelType.Opacity):
                    entry["channels"] = [channel for channel in entry["channels"]
                                         if channel["destChannel"] != "A"]
                source_channels = [channel for channel in entry["channels"]
                                   if not (is_diffuse and channel["destChannel"] == "A")]
                if not any(_has_source(channel, stack, texture_set) for channel in source_channels):
                    missing.append("{}：无对应通道".format(entry["fileName"].replace("$textureSet", prefix)))
                    continue
                if entry["fileName"].endswith("_mask"):
                    for channel in entry["channels"]:
                        if not _has_source(channel, stack, texture_set):
                            channel.update(srcMapType="defaultMap", srcMapName="black", srcChannel="R")
                entry["fileName"] = entry["fileName"].replace("$textureSet", prefix) + tile_suffix
                filename = entry["fileName"]
                if filename.casefold() in names:
                    raise RuntimeError("纹理集名称生成了重复文件名：{}。".format(filename))
                names.add(filename.casefold())
                maps.append(entry)
        for label, usage, source, channels in (() if templates else _MAPS):
            if texture_set.get_mesh_map_resource(usage) is None:
                missing.append("{}：{}".format(texture_name, label))
                continue
            filename = "{}_{}{}".format(prefix, label, tile_suffix)
            if filename.casefold() in names:
                raise RuntimeError(
                    "纹理集名称生成了重复文件名：{}。请调整纹理集名称后重试。"
                    .format(filename))
            names.add(filename.casefold())
            maps.append({
                "fileName": filename,
                "channels": [{
                    "destChannel": channel,
                    "srcChannel": channel,
                    "srcMapType": "meshMap",
                    "srcMapName": source,
                } for channel in channels],
            })
        if not maps:
            continue
        preset_name = "{}_maps_{}".format(map_kind, index)
        config["exportPresets"].append({"name": preset_name, "maps": maps})
        root_path = texture_name
        if texture_set.is_layered_material():
            stacks = texture_set.all_stacks()
            if not stacks:
                raise RuntimeError("纹理集 {} 没有可导出的图层堆栈。".format(texture_name))
            root_path += "/" + stacks[0].name()
        config["exportList"].append({
            "rootPath": root_path,
            "exportPreset": preset_name,
        })
    if not config["exportList"]:
        if templates:
            return config, missing
        raise RuntimeError(
            "纹理集中没有可导出的 Normal、AO 或 Curvature 网格贴图。\n"
            "请先在“纹理集设置 → 网格贴图”中烘焙或指定这些贴图。")
    return config, missing


def plan_mesh_maps(map_kind="mesh"):
    """Return a read-only plan usable by the Painter MCP execute_python tool."""
    config, missing = build_export_config(map_kind)
    materials = {}
    for item, preset in zip(config["exportList"], config["exportPresets"]):
        preview = {**config, "exportList": [item], "exportPresets": [preset]}
        listed = sp_export.list_project_textures(preview)
        materials[item["rootPath"].split("/")[0]] = [
            Path(path).name for group in listed.values() for path in group]
    if map_kind == "project":
        archives = (resolve_archives(sp_project.file_path(), materials, allow_missing=True)
                    if sp_project.file_path() and materials else None)
    else:
        archives = resolve_archives(sp_project.file_path(), materials)
    configs = []
    if archives is None:
        configs.append(config)
    else:
        grouped = {}
        for item, preset in zip(config["exportList"], config["exportPresets"]):
            directory = archives.get(item["rootPath"].split("/")[0], {}).get(
                "output_directory", config["exportPath"])
            if directory not in grouped:
                grouped[directory] = {**config, "exportPath": Path(directory).as_posix(),
                                      "exportList": [], "exportPresets": []}
            grouped[directory]["exportList"].append(item)
            grouped[directory]["exportPresets"].append(preset)
        configs = list(grouped.values())
    paths = []
    for job in configs:
        listed = sp_export.list_project_textures(job)
        job_paths = [Path(path) for group in listed.values() for path in group]
        if any(path.parent != Path(job["exportPath"]) for path in job_paths):
            raise RuntimeError("Painter 生成的文件路径超出了已核验的贴图归档目录。")
        paths.extend(job_paths)
    if not paths and map_kind != "project":
        raise RuntimeError("Painter 没有生成可导出的贴图列表。")
    if len({str(path).casefold() for path in paths}) != len(paths):
        raise RuntimeError("导出文件名重复，请检查纹理集名称或 UV Tile 编号。")
    output_dirs = list(dict.fromkeys(str(Path(job["exportPath"])) for job in configs))
    return {
        "project": sp_project.file_path(),
        "output_directory": output_dirs[0] if len(output_dirs) == 1 else None,
        "output_directories": output_dirs,
        "path_source": ("mixed" if archives and len(archives) < len(materials) else "dcc"
                        if archives else "sp_default" if map_kind == "project" else "spp"),
        "archives": list(archives.values()) if archives is not None else [],
        "files": [str(path) for path in paths],
        "conflicts": [str(path) for path in paths if path.exists()],
        "missing": missing,
        "config": configs[0] if len(configs) == 1 else None,
        "configs": configs,
    }

def export_mesh_maps_data(overwrite=False, map_kind="mesh"):
    """Export assigned mesh maps and return JSON-compatible data without dialogs."""
    plan = plan_mesh_maps(map_kind)
    if plan["conflicts"] and not overwrite:
        raise FileExistsError("已有 {} 张同名贴图；覆盖导出时请指定 overwrite=True。"
                             .format(len(plan["conflicts"])))
    written = set()
    expected = {Path(path) for path in plan["files"]}
    messages = []
    statuses = []
    for config in plan["configs"]:
        Path(config["exportPath"]).mkdir(parents=True, exist_ok=True)
        result = sp_export.export_project_textures(config)
        current = {Path(path) for group in result.textures.values() for path in group}
        written.update(current)
        statuses.append(result.status.name)
        if result.message:
            messages.append(result.message)
        expected_job = {path for path in expected if path.parent == Path(config["exportPath"])}
        if result.status != sp_export.ExportStatus.Cancelled and current != expected_job:
            raise RuntimeError("导出未完整写入所有贴图，之前完成的文件可能已写入。\n{}".format(result.message))
        if result.status == sp_export.ExportStatus.Cancelled:
            break
    invalid = [path.name for path in written
               if not path.is_file() or path.stat().st_size == 0]
    if invalid or (result.status != sp_export.ExportStatus.Cancelled and written != expected):
        raise RuntimeError("导出未完整写入所有贴图。\n{}".format(result.message))
    return {
        "project": plan["project"],
        "output_directory": plan["output_directory"],
        "output_directories": plan["output_directories"],
        "path_source": plan["path_source"],
        "archives": plan["archives"],
        "status": "Cancelled" if "Cancelled" in statuses else next(
            (status for status in statuses if status != "Success"), "Success"),
        "message": "\n".join(messages),
        "files": sorted(str(path) for path in written),
        "missing": plan["missing"],
    }


def export_project_textures_data(overwrite=False):
    """Stage Atom outputs and publish only maps with channels and nonblack pixels."""
    plan = plan_mesh_maps("project")
    files, skipped, messages = [], list(plan["missing"]), []
    status = "Success"
    with TemporaryDirectory(prefix="sp_atom_export_") as directory:
        staged = []
        for index, config in enumerate(plan["configs"]):
            if not config["exportList"]:
                continue
            staging_dir = Path(directory) / str(index)
            staging_dir.mkdir()
            result = sp_export.export_project_textures({**config, "exportPath": staging_dir.as_posix()})
            if result.message:
                messages.append(result.message)
            if result.status == sp_export.ExportStatus.Cancelled:
                status = "Cancelled"
                break
            if result.status != sp_export.ExportStatus.Success:
                raise RuntimeError("ATOM 贴图导出失败：{}".format(result.message))
            current = {Path(path) for group in result.textures.values() for path in group}
            expected = {Path(path).name for path in plan["files"]
                        if Path(path).parent == Path(config["exportPath"])}
            if {path.name for path in current} != expected:
                raise RuntimeError("ATOM 贴图导出不完整，未写入目标目录。")
            for path in sorted(current):
                if path.parent != staging_dir or not path.is_file() or not path.stat().st_size:
                    raise RuntimeError("ATOM 导出返回了无效的临时贴图路径。")
                mask_or_normal = re.search(r"_(?:\d+_mask|nor)(?:_\d+)?$", path.stem) is not None
                is_diffuse = re.search(r"_d(?:_\d+)?$", path.stem) is not None
                if _is_black(path, "RGBA" if mask_or_normal else "RGB", opacity=is_diffuse):
                    skipped.append("{}：纯黑".format(path.name))
                else:
                    if is_diffuse:
                        for preset in config["exportPresets"]:
                            for entry in preset["maps"]:
                                pattern = re.escape(entry["fileName"]).replace(r"\$udim", r"\d+")
                                if (re.fullmatch(pattern, path.stem)
                                        and any(channel["destChannel"] == "A" for channel in entry["channels"])):
                                    _preserve_diffuse_alpha(path)
                    staged.append((path, Path(config["exportPath"]) / path.name))
        if status != "Cancelled":
            conflicts = [target for _, target in staged if target.exists()]
            if conflicts and not overwrite:
                raise FileExistsError("已有 {} 张同名贴图；覆盖导出时请指定 overwrite=True。".format(len(conflicts)))
            for source, target in staged:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                files.append(str(target))
    return {"project": plan["project"], "output_directory": plan["output_directory"],
            "output_directories": plan["output_directories"], "path_source": plan["path_source"],
            "archives": plan["archives"], "status": status, "message": "\n".join(messages),
            "files": sorted(files), "missing": [], "skipped": skipped}


def _is_black(path, channels, opacity=False):
    from PySide6.QtGui import QImage

    image = QImage(str(path))
    if image.isNull():
        raise RuntimeError("无法读取导出贴图以检查纯黑像素：{}".format(path.name))
    image = image.convertToFormat(QImage.Format_RGBA8888)
    data = image.constBits()
    alpha_nonzero = False
    alpha_not_opaque = False
    # Inspect exact 8-bit output in bounded chunks; never downsample small mask details.
    for offset in range(0, image.sizeInBytes(), 1024 * 1024):
        chunk = data[offset:offset + 1024 * 1024]
        for channel in channels:
            pixels = chunk["RGBA".index(channel)::4].tobytes()
            if pixels.count(0) != len(pixels):
                return False
        if opacity:
            alpha = chunk[3::4].tobytes()
            alpha_nonzero |= alpha.count(0) != len(alpha)
            alpha_not_opaque |= alpha.count(255) != len(alpha)
    return not (opacity and alpha_nonzero and alpha_not_opaque)


def _preserve_diffuse_alpha(path):
    # Painter can omit an all-opaque alpha even when Opacity exists in the project.
    with path.open("rb") as source:
        header = source.read(18)
    if len(header) == 18 and header[16] == 32:
        return
    from PySide6.QtGui import QImage

    image = QImage(str(path)).convertToFormat(QImage.Format_RGBA8888)
    if image.isNull():
        raise RuntimeError("无法保留底色贴图的 Alpha：{}".format(path.name))
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0,
                         image.width(), image.height(), 32, 0x28)
    data = image.constBits()
    with path.open("wb") as target:
        target.write(header)
        for offset in range(0, image.sizeInBytes(), 1024 * 1024):
            pixels = bytearray(data[offset:offset + 1024 * 1024])
            pixels[0::4], pixels[2::4] = pixels[2::4], pixels[0::4]
            target.write(pixels)
        target.write(b"\0" * 8 + b"TRUEVISION-XFILE.\0")

from PySide6 import QtCore, QtGui, QtWidgets

import substance_painter.logging as sp_logging
import substance_painter.ui as sp_ui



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
