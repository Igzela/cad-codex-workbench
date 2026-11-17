# 换热器 v2 实测验收

2026-11-17 UTC。跨平台 CAD、实际几何/图纸数据检查及回归 **PASS**；真实 Windows +
SolidWorks 2024 **SKIP / 未实测**。未交付 SLDPRT/SLDASM/SLDDRW，没有使用模拟 COM 作为验收。
本轮实现及产物独立于保留的 [v1 历史记录](kerosene-cooler-acceptance.md)。

## 命令与证据

几何实现提交 `602e8d5`；规格、生成/验证源码及所有产物 SHA 记录在 receipt 与清单中。
随后提交只补充打包、测试、CI、文档与交付证据，不改变已验收的几何生成源码。
Linux x86_64 / Python 3.12.14，build123d 0.13.0、ezdxf 1.4.5、VTK 9.7.2、
pytest 9.2.0、PyYAML 6.0.3、matplotlib 3.11.2、pypdf 6.1.3；.NET SDK 8.0.428。

| 实际执行 | 结果 |
|---|---|
| `python scripts/accept_linux.py --output outputs/acceptance_v2` | PASS，14/14 requirement；包含原有 12 项、小样及完整换热器 |
| 上述入口的 `python -m pytest -q` | **190 passed、1 skipped**，134.50 s；SKIP 为真实 SW 测试 |
| 完整样例生成并实际重解析/校验 | PASS，237.093 s；本机单次测量，非性能保证 |
| 小样生成并实际重解析/校验 | PASS，18.155 s |
| `python docs/acceptance-evidence/compare_geometry.py /workspace/scratch/cad-baseline outputs/acceptance_v2` | PASS，11 个旧 STEP、33 个实体，逐体布尔对称差最大 0.0 mm³ |
| `python scripts/prepare_solidworks.py specs/assemblies/kerosene_cooler.yaml --output outputs/native_v2`，小样同样执行 | PASS，schema 2 输入；15 个 master，完整 250 实例、小样 33 实例 |
| `dotnet build solidworks/csharp/Cooler.csproj -c Release` | PASS，0 warning、0 error |
| `dotnet solidworks/csharp/bin/Release/net8.0/Cooler.dll <build.json> --validate-input` | 两个样例 PASS；明确输出 NOT EXECUTED，仅输入检查 |
| 将校验 receipt 改为 FAIL 并同步刷新其 SHA，再运行 C# 输入检查 | 正确拒绝，exit 1；匹配哈希不能掩盖失败状态 |
| `python scripts/package_cooler.py outputs/acceptance_v2 portfolio/kerosene_cooler_v2 --bundle <full-build.json> --bundle <small-build.json>` | PASS；逐文件 SHA 与压缩包 CRC 检查完成，目标目录已有文件会拒绝覆盖 |
| `powershell -ExecutionPolicy Bypass -File solidworks/accept.ps1 -Config C:/CAD/sw-config.json` | **SKIP / 未实测**，当前环境没有真实 Windows/SW 2024 |

原始 main `43222c8` 的 143 项测试、12 项 requirement 和 generate_all 基线记录保留在 v1 报告。
本轮继续保留 #17/#18 的两条 CLI 修复说明门控测试；新增失败候选隔离、恢复旧 CAD 字节与时间戳、
校验异常/非法返回值、运行中输入变化、长期进程旧源码、打包篡改拒绝等测试。
参数变更及缺参/负值/单位/管距/管数、破损 STEP/DXF/PDF、错孔/缺件/干涉负面测试均在全量 pytest 内。
日志中的预期 STEP 解析错误来自破损文件负面测试。

原始证据：[统一结果](acceptance-evidence/kerosene-cooler-v2/acceptance.json)、
[pytest](acceptance-evidence/kerosene-cooler-v2/pytest.log)、
[需求运行日志](acceptance-evidence/kerosene-cooler-v2/requirements.log)、
[旧几何比较](acceptance-evidence/kerosene-cooler-v2/geometry-regression.json)、
[C# 编译](acceptance-evidence/kerosene-cooler-v2/csharp-build.log)、
[输入负面检查](acceptance-evidence/kerosene-cooler-v2/negative-input.log)。

## 实测模型与图纸

| 完整模型 | 重解析测量/核对结果 |
|---|---|
| 换热管 | 220 根 φ25×2×9000 mm；方形管距 38 mm，每管程 110 根 |
| 壳体 | 内径 850、壁厚 12、管板间壳长 8920 mm |
| 总装实体 | 250 个有效实体；12 块折流板、2 管板、2 管箱、2 平盖、1 隔板、4 主法兰、4 接管、2 鞍座及 220 管 |
| 管板孔 | 两块各 220 个 φ25.5 孔，逐孔坐标与轴线检查 |
| 主连接孔 | 四主法兰与两管板均为 32×φ22、PCD930；建模假设，未作强度合格判断 |
| 管箱流体拓扑 | 实际 STEP 截面：前管箱恰好 2 个分离区域，后管箱 1 个连通区域；两水口的区域归属符合双管程布局 |
| 总几何体积 | 759623812.8483111 mm³；材料密度未定，未虚构质量 |
| 干涉 | 3564 个 AABB 候选均实际布尔检查，无超出 0.5 mm³ 的正体积干涉 |
| 图纸数据 | 21 个实体投影/剖面、21 项测量尺寸、按实际实例统计的 BOM、220 行管孔位置表 |
| PDF/DXF | 3 页 A0，每页 1189×841 mm；DXF 三布局，模型空间管孔与连接孔为 1:1 |

小样 33 个有效实体，总体积 3957976.9661827018 mm³；21 个视图、19 项尺寸；不启用可选连接孔。
允许的接触和间隙见 [参数说明](kerosene-cooler.md)。流体区域检查仅验证理想几何拓扑，
不等于焊接、密封性或液压试验。剖面填充面积从重新导入的 STEP 独立计算后与 DXF 对照，
尺寸核对实体坐标、DIMENSION 测量与比例，禁止假文字替换测量值。

## 使用与限制

[下载完整交付 ZIP](../portfolio/kerosene_cooler_v2/cad-and-native-inputs.zip)，
[查看三张 A0 PDF](../portfolio/kerosene_cooler_v2/kerosene_cooler.pdf)，
[DXF](../portfolio/kerosene_cooler_v2/kerosene_cooler.dxf)，
[孔位表](../portfolio/kerosene_cooler_v2/kerosene_cooler.holes.csv)，
[测量记录](../portfolio/kerosene_cooler_v2/kerosene_cooler.measurements.json)，
[文件哈希](../portfolio/kerosene_cooler_v2/manifest.json)。完整 STEP 和小样位于 ZIP 内。

最短流程：修改 `requirements/assemblies/kerosene_cooler.yaml` 的结构化参数 →
`python scripts/run_requirement.py requirements/assemblies/kerosene_cooler.yaml` →
检查 `outputs/kerosene_cooler.step/.pdf/.dxf/.run.json` → 在 SW 中打开 STEP 检查几何。
STEP 属于导入实体；原生可编辑特征、装配和工程图须按 [Windows 命令](../solidworks/README.md)
在真实 SW 执行。该脚本会修改参数后再运行一次，验证尺寸传播和图纸更新；本机尚未验证这一阶段。

水侧负荷 1514.414 kW、LMTD 39.086503 K、条件性温差修正 F=0.82993572。
裸露面积 154.126536 m² 比题目名义 155 m² 小 0.564%，面积口径待确认。
材料、设计压力/温度、热膨胀、传热/压降、平盖/法兰/管板强度、密封焊接及 GB/T 150/151
适用条款均 **待工程复核**。图纸有基础尺寸与真实剖面，仍缺经审核的制造公差、材料及焊接要求，
排版、剖切标记、标注完备性也需要人工修订；三页 A0 不代表正式毕业设计 2.5 A0 工作量已经获批。
DWG 仅实现 SW 保存及文件头检查，尚无完整解析验收。没有将编译、源码审查或输入检查记作真实 SW 通过。
