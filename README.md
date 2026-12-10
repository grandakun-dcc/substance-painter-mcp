# SubstancePainter-MCP

合并 PainterMCP 与 SubstancePainterMCP 的新 MCP 项目，版本 **1.0.0**。

一个 stdio MCP 服务提供 8 个顶层工具、45 个原生操作、79 个 `workflow.*` 操作，以及 2 个网格贴图导出操作。仓库同时分发 ATOM 项目贴图导出和剪贴板图片导入两个 Painter 插件。外部 Python 环境与 Painter 插件分离；Painter 内只依赖标准库和自带的 PySide6/Adobe API。

## 独立 Python 插件安装

只使用 SP 插件时，从仓库的 `plugins` 目录取这两个文件，直接复制到 Painter 用户目录 `Documents/Adobe/Adobe Substance 3D Painter/python/plugins`：

- `plugins/sp_mesh_maps.py`：导出ATOM项目贴图。
- `plugins/sp_clipboard_texture.py`：粘贴剪贴板图片到 Project / Texture。

重启 Painter，在 **Python → Plugins** 勾选对应脚本即可。两个文件均为完整独立的 Python 插件，只使用 SP 自带的 Python、PySide 和 Painter API，不导入 MCP 包，不需要 `mcp.json`、外部 Python 环境、MCP 安装目录或服务。

导出脚本内置 DCC 目录解析调用：存在本机 Maya Flow 配置并匹配归档规则时，直接运行 `RepoDescriptionParser.exe` 查询 `Link_Texture`；无 DCC 配置或名称未匹配时，直接使用 SP 默认导出路径。DCC 路径冲突、配置损坏或解析器运行报错会提示具体原因。

## MCP 安装与启动（可选）

需要 Python 3.10+、已授权的 Adobe Substance 3D Painter。已在本机 Painter 12.1.5 / 内置 Python 3.13.9、外部 MCP Python 3.11.9 验证，其他版本应以 `painter_describe` 和实际调用结果为准。

安装完成后，将生成的 `mcp.json` 导入支持 stdio 的 MCP 客户端并重新连接。重新部署时按以下步骤执行。

```powershell
.\install.ps1
.\start_painter.ps1 -KeepAlive
```

启动脚本应保留在独立 PowerShell 窗口中。它创建最小化的后台 Painter，不切换现有编辑窗口。无需启用 Adobe 固定端口的 Remote Scripting。

安装目录：`%LOCALAPPDATA%\MCP\SubstancePainter-MCP\.venv`；插件、连接和运行状态：该目录下的 `state`。将生成的 `mcp.json` 导入 TRAE 或其他 MCP 客户端。不同实例使用不同的 `PAINTER_MCP_HOME`、`PAINTER_MCP_CONNECTION` 与插件路径；可复制配置并通过 `start_painter.ps1 -WorkerRoot <独立state路径>` 启动另一个实例，先用相同环境变量执行 `python -m substancepainter_mcp install` 安装该实例插件。

## ATOM 项目贴图导出

`install.ps1` 同时将 `sp_mesh_maps.py` 安装到当前用户的 `Documents/Adobe/Adobe Substance 3D Painter/python/plugins`，Windows 使用系统实际的“文档”目录（支持重定向）。重启日常使用的 Painter，在 **Python → Plugins** 中启用 `sp_mesh_maps`，即可使用“文件”菜单中的“导出ATOM项目贴图”和 `SP_Texture` 工具栏中的同名按钮。

界面只保留 ATOM 项目贴图导出按钮，直接在当前 Painter 工程执行，覆盖同名文件并显示结果。`sp_mesh_maps.py` 已包含完整导出核心和 DCC 路径解析逻辑，安装后即使没有 MCP 目录也可使用。MCP 的网格贴图导出接口独立保留。

同一插件的 **导出ATOM项目贴图** 按钮使用脚本内置的 ATOM 通道规则打包 `_d`、`_m`、`_nor`、`_e`、`_01_mask`、`_02_mask`，输出 8-bit TGA，沿用工程分辨率。DCC 规则匹配到的材质沿用 `Link_Texture` 归档目录，未匹配到的材质使用 SP 自带的默认导出目录（`export.get_default_export_path()`）。没有对应来源通道或实际像素为纯黑的贴图会跳过，结果弹窗列出跳过原因；检查覆盖前先在临时目录导出和检查完整像素，保留极小的非黑细节，临时文件自动清理。

无需安装或选择任何 `.spexp` 导出预设。内置打包规则：`_d` = BaseColor RGB + 可选 Opacity A；`_m` = Metallic R、GB 填黑；`_nor` = OpenGL 法线 RG、AO B、Roughness A；`_e` = Emissive RGB；`_01_mask` = User1–4，`_02_mask` = User5–8，分别写入 RGBA。

`_d` 有 Opacity 通道时输出 RGBA（包括全不透明的 Alpha），没有时输出 RGB。两张 mask 保留 RGBA，不存在的遮罩来源通道填黑；纯黑检查包含 mask 的 Alpha。纯黑底色如果透明度包含有效的非全不透明数据也会保留。跳过的文件不覆盖或删除目标目录中已有的同名文件。

如使用自定义用户插件目录，传入其 `python` 根目录；安装器会记住该位置，后续修复无需重复指定：

```powershell
.\install.ps1 -MeshMapsPython 'D:\PainterUser\python'
```

已有手工安装的同名 `sp_mesh_maps.py` 或自行修改过的托管文件时，安装器会停止并列出冲突。确认替换时使用 `.\install.ps1 -ReplaceEdited`，旧文件先备份到 `state/backups`。更新仓库后重新运行安装命令并重启 Painter；卸载命令同时移除未修改的按钮入口和 MCP 托管文件，保留用户改过的文件及备份。无需单独安装 Codex 技能。

## 剪贴板图片导入

安装器同时安装 `sp_clipboard_texture.py`。重启 Painter，在 **Python → Plugins** 启用 `sp_clipboard_texture`，复制图片内容或截图后，在已打开的项目中按 **Ctrl+Alt+V**，或点击“粘贴图片到项目”。图片导入到 **Project / Texture**，自动命名为 `Clipboard_Texture_日期_时间_微秒`。保留剪贴板提供的透明通道；剪贴板中需要有图片像素，仅复制文字、链接或文件路径无法导入。

导入用 PNG 会保留到项目成功保存或关闭，兼容 Painter 延迟读取；随后自动清理。禁用插件不会提前删除尚未保存图片的来源文件。资源保存到 `.spp` 后随项目保留。

手动安装直接使用 `plugins/sp_clipboard_texture.py`，无需改名。两个插件都不需要启动 MCP 服务或后台 worker。

开发时修改包内的 `archive.py`、`mesh_export.py`、`mesh_maps_plugin.py` 或 `clipboard_texture.py` 后，执行 `PYTHONPATH=src python -m substancepainter_mcp.standalone` 重新生成 `plugins` 目录的独立分发文件；测试会核对分发文件与当前源码一致。安装器也从相同源码生成独立脚本。

## MCP 调用

8 个顶层工具为 `painter_status`、`painter_describe`、`painter_observe`、`painter_run`、`painter_script`、`painter_session`、`painter_request`、`painter_changes`。

先发现操作：

```json
{"domain": "workflow", "limit": 5}
```

在 `painter_describe` 中读取精确参数、可用 API、修改标记及撤销范围，再调用 `painter_run`：

```json
{
  "steps": [
    {"id": "project", "op": "project.info"},
    {"id": "audit", "op": "workflow.audit_project"},
    {"id": "plan", "op": "mesh_maps.plan_export"}
  ]
}
```

`workflow.*` 保留旧工具名和参数，例如 `workflow.inspect_baking`、`workflow.plan_texture_export`、`workflow.get_project_info`。旧项目中的 `confirm`、文件覆盖、允许目录与 raw Python 开关仍适用，但现在这些检查在 Painter worker 进程中执行：启动 worker 前设置 `SP_MCP_PROJECT_ROOTS`、`SP_MCP_EXPORT_ROOTS` 等环境变量。`workflow.execute_python` 默认关闭；`painter_script` 延续 PainterMCP 的完全权限脚本功能。

原生和 workflow 图层引用不同：原生操作使用 `node:...` 引用，workflow 使用整数 UID。不要直接混传；可读取各自的图层列表获得对应引用。

烘焙模式可能没有 active stack；烘焙后检查 mesh maps 或图层时请显式传 `texture_set`，避免依赖界面当前选择。

一次调用最多 64 步。`execution_available:false` 表示排队或执行中，用同一 `request_id` 查询 `painter_request`；不能把受理当成完成。请求结果保留 15 分钟，重启或过期后要先检查工程状态。`undo:"layerstack"` 仅支持原生图层堆栈操作和只读步骤，提供原生分组撤销，**不会在失败时自动回滚**。workflow 修改、工程切换、烘焙与文件导出不能加入该撤销范围。

## 批量网格贴图导出

```powershell
$pythonExe = "$env:LOCALAPPDATA\MCP\SubstancePainter-MCP\.venv\Scripts\python.exe"
& $pythonExe .\batch_export.py --status
& $pythonExe .\batch_export.py --project 'Y:\...\_SPFile\example.spp' --dry-run
& $pythonExe .\batch_export.py --project 'Y:\...\_SPFile\example.spp' --overwrite
& $pythonExe .\batch_export.py --folder 'D:\GameProject\Character' --recursive --overwrite
```

从纹理集已指定的网格贴图导出 **Normal / AO / Curvature**，文件为真实 8-bit TGA，名称 `<纹理集名>_Normal.tga` 等；UDIM 加实际 tile 后缀。优先使用本机 DCC 规则识别的 ArtRaw/P4 工作区 `Link_Texture` 目录；未配置 Maya Flow 时，使用 SPP 所在目录的上一级下的 `SP_Texture`。保持工程贴图分辨率，只导出已有 mesh maps，缺少的项目会报告并跳过。

归档查询复用 xiaota 导出工具的 `RepoDescriptionParser.exe` 和本机规则文件，沿用 `fileName`、`repoRoot`、`platform=Maya`、`unityProjectPath` 协议。自动从 `MAYA_MODULE_PATH`（Windows 包括用户及系统环境变量）发现 `scripts/jn_settings.json`，读取 `ArtRawProjectPath` 与 `UnityProjectPath`。多配置或自定义位置可在启动 Painter 前设置：

```powershell
$env:PAINTER_DCC_SETTINGS = 'D:\Tools\MayaFlow\scripts\jn_settings.json'
```

每个纹理集的材质名称通过同一个 `.fbx` 规则入口识别归属，取模型归档目录旁的 `Link_Texture`；若规则提供贴图或 `.material` 专属地址，也会查询并校验资产归属一致。名称不匹配、非法字符、未确定的多候选、不同资产目录、越出归档根目录及解析器错误都会阻止导出，已配置但失效的规则不会静默改用本地目录。这里校验材质名称及归档位置，不要求已有 `.material` 文件，也不解析其内容。

一次导出会先检查全部纹理集和同名文件冲突，再按目标目录分组写入。计划和结果包含 `path_source`、`archives`、`output_directories`；多目录时 `output_directory` 为 `null`。规则查询在临时目录运行，不修改 Maya Flow 原有的 `ParseInputs` / `ParseResults`，也不执行 P4 checkout、提交或 Unity 导入。规则和解析器由使用者本机提供，不包含在此仓库或 wheel 中。

批处理核验 worker PID、runtime 和源 SPP SHA-256；不保存源 SPP。拒绝切走批次开始前有未保存修改的工程。批次结束后恢复原工程或原始空状态；批次自行产生的导出设置 dirty 可被丢弃。同名文件默认拒绝覆盖，传 `--overwrite` 才覆盖。

## 维护

```powershell
& $pythonExe -m substancepainter_mcp doctor
& $pythonExe -m substancepainter_mcp repair
& $pythonExe -m substancepainter_mcp uninstall
```

修复和卸载保护用户改动过的托管文件；`repair --replace-edited` 会先备份。安装器只管理此 fork 的文件。此项目不启用上游自动更新，升级需要重新安装本项目并重启 worker/MCP 客户端。

开发验证：

```powershell
& $pythonExe -m pip install '.[dev]'
& $pythonExe -m pytest --basetemp "$env:TEMP\SubstancePainter-MCP-tests"
```

见 `VALIDATION.md`、`evaluations.xml` 和 `THIRD_PARTY_NOTICES.md`。两份上游 MIT 许可证已保留。
