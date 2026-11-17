# 列管式煤油冷却器验收记录

这是保留的 **v1 历史验收**。当前实现、图纸和证据见 [v2 验收](cooler-v2-acceptance.md)；
下列 v1 测试数量和产物不作为 v2 的验收记录。

执行日期：2026-11-17 UTC。基线 main `43222c859ab42ce550d300d46d94c3288faf60b0`；
Linux 最终验收对应实现提交 `1b06ac1`，后续提交补充交付证据及 Windows 脚本保护。
结论：跨平台参数化建模、装配 STEP、DXF/PDF、几何校验与原有回归已跑通。
**真实 Windows + SolidWorks 2024 原生建模/装配/工程图及修改后重跑：SKIP / 未实测。**
没有生成或声称交付 SLDPRT、SLDASM、SLDDRW；没有使用模拟 API 替代验收。

## 命令和实际结果

Python 3.12.14，Linux x86_64；build123d 0.13.0、ezdxf 1.4.5、VTK 9.7.2、
PyYAML 6.0.3、pytest 9.2.0、pypdf 6.1.3、matplotlib 3.11.2；.NET SDK 8.0.428。
完整环境及文件 SHA 见 [acceptance.json](acceptance-evidence/kerosene-cooler/acceptance.json)。

| 验收 | 执行命令/方式 | 实际结果 |
|---|---|---|
| 原始基线 pytest | `python -m pytest -q`，未修改的 main | PASS，143 项 |
| 原始 requirement | 遍历原有 12 个 requirement，调用既有 run_requirement | PASS，12/12 |
| 原始 generate_all | 独立 detached worktree 的 `python scripts/generate_all.py` | PASS；原 portfolio 未覆盖；VTK 无 DISPLAY 警告后离屏导出完成 |
| 小样端到端 | `python scripts/run_requirement.py requirements/assemblies/kerosene_cooler_small.yaml` | PASS，33 个有效实体、两板各 12 孔、3 页 A0 |
| 完整规模端到端 | `python scripts/run_requirement.py requirements/assemblies/kerosene_cooler.yaml` | PASS，250 个有效实体、两板各 220 孔、3 页 A0 |
| 最终统一验收 | `python scripts/accept_linux.py` | PASS，14/14 requirement；完整样例生成/校验 108.703 s，小样 2.896 s；这是本机一次测量，不是性能保证 |
| 最终全量测试 | 上述脚本执行 `python -m pytest -q` | **170 PASS、1 SKIP**，36.45 s；SKIP 是真实 SW 测试 |
| 旧 STEP 几何回归 | `python docs/acceptance-evidence/compare_geometry.py /workspace/scratch/cad-baseline outputs/acceptance` | PASS，11 文件/33 实体，逐体布尔对称差最大 0.0 mm³；容差 0.5 mm³；不要求 STEP 元数据二进制相同 |
| Native 输入准备 | `python scripts/prepare_solidworks.py specs/assemblies/kerosene_cooler.yaml`，小样同样执行 | PASS；15 种 master（9 种原生特征目标、6 种导入辅助件），参数/参考几何 SHA 均记录 |
| C# 编译 | `dotnet build solidworks/csharp/Cooler.csproj -c Release` | PASS，0 warning、0 error |
| C# 输入运行 | `dotnet .../Cooler.dll <build.json> --validate-input` | PASS，小样 33 实例/完整 250 实例；输出明确 NOT EXECUTED |
| 输入负面检查 | 篡改 reference_sha256 后运行同一入口 | PASS（正确拒绝），exit 1、Reference SHA mismatch；无 COM 调用 |
| Windows 原生端到端 | `solidworks/accept.ps1 -Config <本机配置>`；独立手动 workflow/可选 pytest | **SKIP / 未实测**，当前环境没有真实 Windows/SW |

测试包括管径、管长、管数、管距/壳径变更后重新导出测量，负值、缺参、非法数量、单位、孔间距，
损坏 STEP/DXF/PDF，错孔位、缺件和实体重叠，生成失败及 repair note 拦截。
原 #17/#18 两套 CLI 重跑保护测试完整保留，继续检查相同时间拒绝、新源允许、失败保留、成功清理。
负面 STEP 测试会使 OCP 向日志输出预期的 `ERR StepFile`；对应测试验证解析失败，并非未处理的验收失败。

## 实测几何和交付

| 项目 | 完整样例测量 |
|---|---|
| 管阵列 | 220 根 φ25×2，9000 mm；中心方距 38 mm，每管程 110 根 |
| 管板孔 | 前后各 220 个，φ25.5，位置/平行 Z 轴逐孔核对 |
| 壳体 | ID850、壁厚12，管板之间有效壳长8920 mm |
| 零件数量 | 250，包含 12 折流板、2 管箱、2 平盖、隔板、4 主法兰、4 接管、2 鞍座 |
| 总几何体积 | 761813298.829519 mm³；未指定材料密度，不虚构 kg 质量 |
| 干涉 | 3564 个 AABB 相交候选全部实际布尔检查，无超出 0.5 mm³ 的正体积干涉 |
| PDF/DXF | PDF 3 页，每页 1189×841 mm；DXF 三个 A0 布局，模型空间孔阵列为 1:1 |
| 工艺诊断 | 水侧 1514.414 kW；LMTD 39.086503 K；条件性 F 0.829936；裸露面积154.126536 m² |

允许的零体积接触及管孔间隙在 [参数说明](kerosene-cooler.md) 中列明。
每个 STEP 实例的体积和包围盒、实际孔数、干涉统计见
[测量记录](../portfolio/kerosene_cooler/kerosene_cooler.measurements.json)。

可直接下载：

- [完整 STEP/DXF/PDF、小样、native 输入及日志压缩包](../portfolio/kerosene_cooler/cad-and-native-inputs.zip)
- [三张 A0 PDF](../portfolio/kerosene_cooler/kerosene_cooler.pdf)
- [DXF](../portfolio/kerosene_cooler/kerosene_cooler.dxf)
- [文件大小和 SHA256](../portfolio/kerosene_cooler/manifest.json)

解压后 `kerosene_cooler/kerosene_cooler.step` 可在 SolidWorks 打开检查几何；它不是原生特征零件。
`solidworks-input/build.json` 和同目录参考 STEP 可供 C# 程序使用；原生输出须在真实 SW 中生成。
原始 CAD/原有 portfolio 文件没有修改。CI 上传新生成 STEP/DXF/PDF/测量记录；
Windows workflow 仅手动触发，需带 `Windows, solidworks-2024` 标签且以交互桌面运行的自托管 runner。

## 未实测和工程复核边界

SW 程序实现了原生草图/拉伸/切除、重复 master、固定装配、关联视图/剖视图/模型尺寸/BOM、
保存/重开/重建检查及导出；其 API 返回值检查代码编译通过，但 COM 调度、模板差异、剖切线、
尺寸导入、布局及参数更新必须由真实 SW 验证，不能从编译或静态审查推导运行成功。
DWG 仅检查 API 保存结果和文件头；没有 DWG 全文解析器。DXF/PDF/STEP 已实际解析。

三张 A0 只是支持达到目标纸张量，Linux 图纸是参数化示意，不能认定正式 2.5 A0 制图工作量合格。
平盖、主法兰环、支座、厚度和固定管板结构均未按完整标准条款校核；缺少煤油物性和材料依据。
热平衡、裸露面积口径、实际 U、流速/压降、强度、密封连接、差胀、焊接和正式制图规范，
均为 **待工程复核**。标准版本及选择依据见 [技术选型](cad-technology-selection.md) 和参数说明。
