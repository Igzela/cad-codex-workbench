# CAD 技术选型记录（2026-11-17）

v2 延续相同选型，直接复用 build123d/OCCT 的 `project_to_viewport`、实体平面相交与现有 DXF/PDF 工具，
不新增 CAD 内核。图纸由实际 B-rep 生成并按截面积、尺寸与实例数据复核，见 [v2 完善记录](cooler-v2-workflow.md)。

继续使用 `requirement → spec → build123d/ezdxf → 重解析校验 → SW 原生文件/图纸`。
复用原有字段读取、规格编译、生成分派、几何工具、修复说明和重跑门控；不更换 CAD 内核。
新增唯一轻量运行依赖 pypdf 6.1.3，用于真正解析页数、纸张和内容。
PDF 绘制使用 VTK 已带入的 matplotlib 与 ezdxf drawing；没有新增 CAD 服务或框架。

| 原始来源/实际阅读代码 | 许可证、依赖与维护观察 | 决定与限制 |
|---|---|---|
| [SW 2024 API](https://help.solidworks.com/2024/english/api/)：FeatureExtrusion2、FeatureCut3、OpenDoc6、SaveAs3、GetErrorCode2、CreateSectionViewAt5、SetupSheet6/NewSheet4、InsertModelAnnotations3、InsertBomTable4 | 商业 SW 许可/Windows COM，2024 版官方签名；示例为演示，不能作为实测证据 | 简单独立 C#/.NET 8 进程，动态 COM，无 SDK DLL 分发；支持一个 tube master、孔草图/切除、装配、原生工程图。编译和 JSON 输入检查已执行；SW 32.x 运行未实测 |
| [CodeStack 插入组件宏](https://github.com/xarial/codestack/blob/0cde3849a184cdbbface61238ef431a6ebb9d530/solidworks-api/document/assembly/components/add/Macro.vba) | MIT；实际代码先 OpenDoc 再 AddComponent，另示 AddComponents；default HEAD 2026-05-07 | 复用“插入前先装载模型”的 API 用法认识，未复制宏代码。所有 native masters 保存/重新打开后保持加载，再 AddComponent5；固定变换放置，不声称 mate solver |
| [xCAD SwApplication.cs](https://github.com/xarial/xcad/blob/f9feb293f74576a6a5dbb3ffcca99502e0a257ed/src/SolidWorks/SwApplication.cs) | MIT；依赖 SW interop、版本/生命周期和 .NET 生态；default HEAD 2026-02-25，仓库 pushed 2026-09-28 | 不引入。一次性 15 种主件的脚本不需要其对象生命周期/多 CAD 抽象；未在 SW2024 执行 xCAD，不能从 README 的多版本声明推导兼容验收 |
| [build123d exporters3d.py](https://github.com/gumyr/build123d/blob/811152240553fd5ca4c015bb94c3aef50602fc6c/src/build123d/exporters3d.py) 及安装的 0.13.0 源码 | Apache-2.0；Python/OCP；default HEAD 2026-11-14；现有 pin 0.13.0 | 保留内核/导出。实测 STEP 引用同一拓扑的名称可能被最后实例覆盖，独立 deepcopy 保留唯一产品名；管几何只设计一次，实例复用。以几何量而非 STEP 二进制稳定性判定回归 |
| [build123d-mcp server.py](https://github.com/pzfreo/build123d-mcp/blob/ffa873d7e763a34eed2b49a8c2fbc908b622a71d/src/build123d_mcp/server.py) 和 pyproject | Apache-2.0；当前源码 MCP 2、build123d >=0.10,<0.14、VTK，更多 worker/transport 依赖；default HEAD 2026-11-16 | 保留仓库原有可选入口，不把 MCP 当建模或校验替代品；本次没有重跑历史 MCP 服务验收，也不引入新 server |
| [CadQuery 导出实现](https://github.com/CadQuery/cadquery/blob/aa9f0d7fd835850dfeffe896290f857b80d64b35/cadquery/occ_impl/exporters/__init__.py) 和 LICENSE | LICENSE 实文为 Apache-2.0（GitHub metadata 标成 Other，不能只看元数据）；Python/OCP；HEAD 2026-11-16 | 不换内核，不再建第二套参数系统；现有目录叫 cadquery，实际已有工作内核是 build123d |
| [FreeCAD TechDraw DrawViewSection.cpp](https://github.com/FreeCAD/FreeCAD/blob/9fc061fd4cc30ad9ce593a0e3670c8f3700558ca/src/Mod/TechDraw/App/DrawViewSection.cpp) 和根 LICENSE | LGPL-2.1；源码确有 sectionExec、投影/裁切逻辑，需 FreeCAD 文档对象和运行时；HEAD 2026-11-16 | 不新增 FreeCAD/Qt 运行时。Linux 继续用现有内核生成 DXF/PDF，v2 已补实体投影/剖切；SW 负责原生关联剖视入口。没有运行 TechDraw，未声称其原生文件可直接变成 SLDDRW |

上述维护观察只是实际读取 default HEAD/仓库元数据的日期，不能等同于发布稳定性或 SW2024 兼容测试。
原始许可证已阅读；未把第三方示例直接 vendor 进本仓库。

SW API 核对得到的具体约束：API 长度用米；SaveAs3 必须检查 bool、errors 和 warnings；
中性格式导出前激活文档并清选择；OpenDoc6 不自动激活，外来 STEP 应 LoadFile4；
FeatureCut3 默认方向与草图法向相反；CreateSectionViewAt5 之前必须选中剖切线；
图纸模板 None=13、A0 paper=11，所有模型尺寸标志=8；空 PDF ExportData 表示输出全部页。
这些已经体现在代码中，仍不能代替本地 COM/模板/图纸出图测试。

## 仓库审查结论

最新 main 核实为 `43222c859ab42ce550d300d46d94c3288faf60b0`。
PR #12 加入 run_loop；#13 编译 requirement；#14/#15 纳入 CI/补齐 12 个 requirement；
#16 next_edit；#17 时间门控；#18 于 2026-11-17 00:22:25 UTC 已合并，当前无开放 PR。
实际比较 `60de172..43222c8`：#18 增加 146 行测试、相对 spec 路径标准化、动态默认生成目录、
排除 render_png.py。两套测试现已在 main，保留不重写、不重复 cherry-pick，不操作 #18 状态。
基线为 143 pytest PASS、12 requirement PASS；不是 PR 描述里的旧测试数量。
原有 SolidWorks/macros/csharp/validators 在基线仅有 README，没有可运行 native 实现。
README 的历史 MCP 成功记录只作为历史记录，此次未冒充重新执行。

标准适用性和工程假设见 [换热器说明](kerosene-cooler.md)；目录版本已核实，完整条款没有足够依据，
所以没有压力容器、流速、压降、U 或强度“合格”结论。
