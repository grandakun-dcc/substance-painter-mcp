"""Resolve archive paths with the locally installed Maya Flow repository parser."""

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
