---
name: proteus-skills
description: 使用 proteus-automatic-api Python 库创建、编辑和验证真实 Proteus/ISIS 工程（支持 Proteus 8.16 与 Proteus 9 Professional），加载 MCU 固件、操作电路并读取仿真结果。用于用户要求 Proteus Skills、操作 .pdsprj、Proteus 自动化或在 Proteus 中仿真测试电路的任务；普通电路讲解和概念配图不需要此技能。
license: MIT
---

# Proteus Skills (Proteus 8.16 + Proteus 9 Professional)

> **Attribution:** Adapted from [kudoumakoto6523-design/proteus-skills](https://github.com/kudoumakoto6523-design/proteus-skills) and [kudoumakoto6523-design/Proteus_automatic_package](https://github.com/kudoumakoto6523-design/Proteus_automatic_package) (MIT License), extended with native **Proteus 9 Professional (x64 / Qt5)** support (`v610` `.LIB` catalog parser, `FILEVER="905"` / `CDB v9` `.pdsprj` codec, and clean Windows UI Automation simulation controls).

通过内置的 `proteus_automatic_api`（位于本技能目录 `vendor/proteus-automatic-api/api/`）交付可继续编辑的 `.pdsprj` 及可核对的原生仿真结果。技能名称是 **Proteus Skills**，调用名是 `$proteus-skills`。

---

## 环境准备与快速验证 (Portable Setup)

在技能目录下运行内置引导脚本（自动创建 `<skill-dir>/.venv-proteus` 并指向内置 Proteus 8/9 兼容 API，无需从上游覆盖更新）：

```powershell
python "<skill-dir>/scripts/setup_proteus9.py"
```

脚本会返回 JSON（包含 `python` 解释器路径、自动检测到的 `library_dir`、`template_source`、`pds_executable` 及 `is_proteus9` 标志）。**不要运行 `scripts/ensure_library.py --update`**，因为上游 `0.2.0` 仅支持 Proteus 8.16。

### 非破坏性冒烟测试 (Smoke Test)

```powershell
"<skill-dir>/.venv-proteus/Scripts/python.exe" -c "import proteus_automatic_api as p; lib = p.Library(); print('Devices:', len(lib._entries), 'Skipped:', len(lib.skipped))"
```

在已安装 Proteus 9 Professional 的 Windows 机器上，该命令会自动扫描 `%LOCALAPPDATA%\Labcenter Electronics\Proteus 9 Professional\Library` 并索引全部 `v610` / `v400` 器件库。

---

## Proteus 9 vs Proteus 8.16 能力说明

| 能力 | Proteus 9 Professional (`9.0.x`, x64 Qt5) | Proteus 8.16 SP3 (`8.16.36097`, x86) |
|---|---|---|
| **路径自动检测** | 自动检测 `%LOCALAPPDATA%\Programs\Labcenter Electronics\Proteus 9 Professional\Bin\PDS.exe`、`\Library`、`\Samples\Graph Based Simulation\Rescap.pdsprj` | 支持手动传入路径参数或默认路径 |
| **器件库查询与导入 (`Library`, `Circuit.import_device`)** | 完整支持 `v610` 与 `v400` `.LIB`（引脚、模型、封装全解析） | 支持 `v400` `.LIB` |
| **原理图新建/编辑/重开 (`Project`, `Circuit`)** | 完整支持 `FILEVER="905"` / `CDB v9` / `0xFB 0xFF` 定义组、元件、连线、结点、电源/地端子 | 完整支持 `FILEVER="840"/"847"` / `CDB v7` |
| **原生会话与仿真控制 (`Session`, `Simulation`)** | 通过 Windows UI Automation (`proteus9_uia.py`) 驱动 `start()`、`pause()`、`stop()`、`close()` 并实时读取 `StatusBar` 仿真时钟（无 DLL 内存读取） | 通过 Win32 菜单与 WINCORE 状态栏驱动 |
| **实时按键/开关内存读回 (`interactive_native.py`)** | 不适用（仅限 32 位 8.16 构建）；Proteus 9 推荐使用 **Generator Scripts**、时钟/脉冲源或 `LOGICSTATE` 属性激励 | 支持 `bind_controls` / `press` / `release` / `set_switch` |

---

## 工作流与操作规范

所有 Proteus 操作应优先通过 `proteus_automatic_api` 公开 API 完成，包括选件、放置、连线、属性配置、仿真启动/暂停/停止和结果读取。库未覆盖的操作必须明确报告能力缺口，不伪造仿真结果。

### 任务路由

| 任务 | 推荐接口与参考 |
|---|---|
| 检索器件库 | `Library().search(query)` / `Library().get(name, library)` |
| 新建或编辑原理图、元件、连线、电源/地端子 | [原理图与网表](references/api-workflows.md)：`Circuit`、`Circuit.open`、`Circuit.import_device`、`add`、`connect`、`add_terminal`、`save` |
| 启动 Proteus、控制仿真启停与读取实时仿真时钟 | [单片机仿真](references/api-workflows.md)：`Session`、`Simulation`（`start`、`pause`、`stop`、`status`）、`firmware_info`、`extract_firmware` |
| 按钮与开关（Proteus 8.16） | [交互控制](references/interactive-controls.md)：`bind_controls` → 保存重开 → `press/release/set_switch` |
| 电压、电流、波形 CSV（Proteus 8.16 / 已有图表） | [图表与模拟量](references/api-workflows.md)：`graphs`、`export_graph`、`sample_graph` |

### 编辑与验证顺序

1. 确定新建还是打开已有 `.pdsprj`，以及输出路径、器件/固件和待验证行为。
2. **新建用 `Circuit()`（自动选择默认 `Rescap.pdsprj` 模板）或 `Circuit(template_project=...)`；改已有工程用 `Circuit.open(path)`**。
3. 通过 `Library().search(...)` 查器件后，用 `circuit.import_device(name, library=...)` 导入器件（支持从 Proteus 9 `v610` `.LIB` 直接导入），再用 `add` / `connect` / `add_terminal` 构建电路并 `save(output_path, overwrite=True)`。
4. 用 `Circuit.open(output_path)` 回读验证元件与连线完整性；需要实机仿真验证时，用 `Session(output_path)` 和 `Simulation(session)` 启动并读取 `sim.status()` 确认无报错且仿真时钟正常推进，最后 `session.close()` 干净退出。
5. 永远不要覆盖原始官方样例文件；始终输出到独立的工作目录副本。
