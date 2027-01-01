# V4 零件加工图工作流

主入口使用 [上游 V4 专业零件预览版 1.5.15](https://github.com/wyhqyhyyzyq/step-three-view-toolkit/releases/tag/v4.0.0-preview.1)。V4 是模型主导的 MCP 工具集。仓库提供两个使用层次，先快速生成带真实投影的底稿，或让支持 MCP 的模型直接使用 V4 全套工具规划加工图。两条路径都需要人工审图。V4 不支持正式装配图，不能给 BEM800 整机签审。

## 安装一次

在仓库根目录使用已安装 requirements.txt 的 Python 3.12。安装器下载独立 ZIP，按下列 SHA-256 校验，解压到新的独立目录，再运行上游安装器。源码仓库的默认 ZIP 不含这套 V4 运行时。仅在信任该发行包时运行，安装上游依赖需要网络或已配置的本地缓存。

```text
6bf20b53cfd05e6078a54e8877e23ac3497f53d129a12aaacdf41cad602170cc
```

准备合法取得的字体。Linux CI 使用 FandolFang-Regular.otf、NotoSansCJKsc-Regular.otf 和 osifont.ttf，固定标签使用 Ubuntu texlive-lang-chinese 中的 Fandol 字体。即使文件同名，若字节不同也可能无法获取预制图框。通过实测的 FandolFang-Regular.otf SHA-256 为 `d838ad32ce2244d8144f408c37fe71065aba6fbbc80759a4d2aa2033948d5bc9`。来源见 [验证工作流](../.github/workflows/three-view.yml)。字体需要放在指定目录，不能仅用近似字体重命名。上游会检验实际字形，未通过时停止。默认不下载 FreeCAD，不注册全局服务。

```sh
python scripts/install_three_view_v4.py ../cad-v4 --font-dir /path/to/fonts
```

已有发行包可追加 `--archive /path/to/step-three-view-v4-part-machining-1.5.15-preview.zip`。上游创建独立依赖和校验记录，勿移动已安装目录。已有合格安装可直接指定包含 edition.json 的目录。

## 从 CX 参数直接出图

安装一次后可将环境变量 `CAD_V4_HOME` 设为受信任的 V4 安装目录绝对路径。显式 `--toolkit` 优先。无需在每次调用时重复指定目录。

```sh
python scripts/three_view.py examples/cx_flange.yaml
python scripts/three_view.py examples/cx_flange.yaml --check outputs/three_view/run-XXXX/workbench.json
```

第二条使用第一条返回的实际目录。专业模式沿用下方 MCP 配置，将 STEP 参数换为 YAML 的绝对路径即可。模型需能读本地工作区，先看原始 YAML 和本次 drawing_brief.json，再按实际预览选图。该文件随任务生成，未自动注入模型上下文。使用客户端时请将 CAD_V4_HOME 传入服务环境，或指定 --toolkit。

每次重跑都建立新目录。CX 生成单件，导出后回读对比体积、实体数、有效性和包围盒，再执行 STEP 预检。drawing_brief.json 记录参数、设计备注、回读结果及源摘要。图纸要求仅供模型选图、核查，未自动写入图纸。修改输入后重新执行第一条命令，旧图保留。`--check` 比对当前输入、暂存源、设计摘要和全部已登记 DXF 的字节哈希，拒绝无图或检查失败的记录。它信任本地报告，仅判断文件一致性，不判断图纸完整性或签审状态。修改注释也要重跑。

使用独立的单件 YAML，必填 part_id（文本）、units（mm）、kind 和 parameters。可选 drawing 内 material、datums、tolerances、requirements 均为文本。以下长度均为毫米，字段名中的 r 代表半径。不能直接传整机 YAML 或外部验收契约。

| kind | parameters |
|---|---|
| flange | od, bore_d, thickness, bcd, bolt_count, bolt_d |
| shaft | segments 为多段 [半径, 长度] |
| tube | outer_r, wall_t, length |
| tubesheet | sheet_r, thickness, hole_r, centers 为 [x,y] 列表，可选 min_edge_web, min_ligament |
| pillow_block | base_l, base_w, base_h, bore_r, housing_r, center_h, mount_hole_r, mount_pitch |

## 快速生成一张可编辑底稿

```sh
python scripts/three_view.py portfolio/housing_v1.step --toolkit ../cad-v4
```

每次在 outputs/three_view/run-* 建立独立工作区，支持用 --out 指定父目录。先通过 R08 STEP 静态检查，再向实际 V4 服务请求实体清单、单件用途契约、真实多视角预览和固定图框。保存 tools.json、inventory.json、contract.json、visual_preview.json。核对输入摘要和空白原生图哈希后，由工作台 OCCT 隐线投影生成第一角主视、俯视及左视，使用各自的可见和隐藏图层。俯视在下，左视在右。独立重开 DXF，按 0.05 mm 复核每个投影的边界，再执行 R07 图面检查。

入口只生成 1:1 未装订 A3 和三个可编辑外形尺寸，采用固定视向，实际预览供后续看图决策。图幅不合适时停止。零件加工需要的孔深、剖面、定位尺寸、公差、标题栏与正式 PDF 必须继续在专业流程中完成。不会自动切换到其他引擎。

打开 workbench.json 查看相对 DXF 路径和审查状态。退出码 0 表示底稿进入人工复核，1 表示错误或图面检查失败。检查 step_lint.json 与 *_lint.json。R08 不替代外部 STEP 独立尺寸验收，仍可使用 scripts/verify_step.py 和设计侧 YAML 契约。

## 让模型直接使用全部 V4 能力

在 MCP 客户端中新建 stdio 服务，命令填本仓库 Python 3.12 的绝对路径。将下列参数中的示例替换为实际绝对路径。

```json
["/absolute/path/cad-codex-workbench/scripts/three_view.py", "/absolute/path/part.step", "--toolkit", "/absolute/path/cad-v4", "--mode", "mcp", "--out", "/absolute/path/jobs"]
```

工作台将指定 STEP 复制为独立会话中的 input/model.step，执行 R08 预检后将标准输入输出交给 V4。服务退出后复查 part-machining-output 下的 DXF。session_closed 只表示会话结束，不能据此推断图纸已生成或获批。使用官方启动器保留字体、依赖、版本、底图与安装回执检查。每次任务在同一个会话中完成，不能借用前次图框回执。给模型的示例指令如下。

> 使用 V4 处理 input/model.step 的单件加工图审查。先查 pro_edition_status、pro_strict_inventory 和 professional_reference，确认零件身份与用途后建立 pro_source_contract。按特征选读专项卡，先用 pro_source_visual_preview 和 pro_source_visual_image 查看真实零件，再调用 pro_projection_options 比较视向。先用 pro_fixed_sheet_template 取得原生底图，再按当前工具 schema 准备剖视、尺寸和图面布局。仅填写有来源的字段，保留未解决项。重开原生图和实际打印 PDF，按 pro_strict_validate 等适用工具独立复核。给出文件、未覆盖项与待签审结论，不推断公差或制造批准。

## 无外部安装时

显式运行 `python scripts/three_view.py portfolio/housing_v1.step --mode preview` 可使用本仓库原生 OCCT 三视图预览。这条路径没有 V4 图框、MCP 或专业审查记录。
