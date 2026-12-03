"""One-click export of the mesh maps assigned in Texture Set Settings."""

from pathlib import Path
import re

import substance_painter.export as sp_export
import substance_painter.project as sp_project
import substance_painter.textureset as sp_textureset

from .archive import resolve_archives


_MAPS = (
    ("Normal", sp_textureset.MeshMapUsage.Normal, "normal_base", "RGB"),
    ("AO", sp_textureset.MeshMapUsage.AO, "ambient_occlusion", "L"),
    ("Curvature", sp_textureset.MeshMapUsage.Curvature, "curvature", "L"),
)


def _filename_part(value):
    return re.sub(r'[<>:"/\\|?*$\x00-\x1f]', "_", value).strip(" .") or "Unnamed"


def build_export_config():
    """Read the current project and prepare an export without changing it."""
    if not sp_project.is_open():
        raise RuntimeError("请先打开一个 Substance 3D Painter 工程。")
    if sp_project.is_busy():
        raise RuntimeError("Painter 正在处理任务，请完成烘焙或其他操作后再导出。")
    project_file = sp_project.file_path()
    if not project_file:
        raise RuntimeError("请先保存当前工程为 .spp 文件，以确定导出目录。")

    project_path = Path(project_file)
    output_dir = project_path.parent.parent / "SP_Texture"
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
                "paddingAlgorithm": "passthrough",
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
        for label, usage, source, channels in _MAPS:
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
        preset_name = "mesh_maps_{}".format(index)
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
        raise RuntimeError(
            "纹理集中没有可导出的 Normal、AO 或 Curvature 网格贴图。\n"
            "请先在“纹理集设置 → 网格贴图”中烘焙或指定这些贴图。")
    return config, missing


def plan_mesh_maps():
    """Return a read-only plan usable by the Painter MCP execute_python tool."""
    config, missing = build_export_config()
    materials = {}
    for item, preset in zip(config["exportList"], config["exportPresets"]):
        preview = {**config, "exportList": [item], "exportPresets": [preset]}
        listed = sp_export.list_project_textures(preview)
        materials[item["rootPath"].split("/")[0]] = [
            Path(path).name for group in listed.values() for path in group]
    archives = resolve_archives(sp_project.file_path(), materials)
    configs = []
    if archives is None:
        configs.append(config)
    else:
        grouped = {}
        for item, preset in zip(config["exportList"], config["exportPresets"]):
            directory = archives[item["rootPath"].split("/")[0]]["output_directory"]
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
    if not paths:
        raise RuntimeError("Painter 没有生成可导出的贴图列表。")
    if len({str(path).casefold() for path in paths}) != len(paths):
        raise RuntimeError("导出文件名重复，请检查纹理集名称或 UV Tile 编号。")
    output_dirs = list(dict.fromkeys(str(Path(job["exportPath"])) for job in configs))
    return {
        "project": sp_project.file_path(),
        "output_directory": output_dirs[0] if len(output_dirs) == 1 else None,
        "output_directories": output_dirs,
        "path_source": "dcc" if archives is not None else "spp",
        "archives": list(archives.values()) if archives is not None else [],
        "files": [str(path) for path in paths],
        "conflicts": [str(path) for path in paths if path.exists()],
        "missing": missing,
        "config": configs[0] if len(configs) == 1 else None,
        "configs": configs,
    }

def export_mesh_maps_data(overwrite=False):
    """Export assigned mesh maps and return JSON-compatible data without dialogs."""
    plan = plan_mesh_maps()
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
