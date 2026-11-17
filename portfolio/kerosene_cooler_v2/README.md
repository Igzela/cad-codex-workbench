# 煤油冷却器 v2 审阅交付

`cad-and-native-inputs.zip` 包含完整与小样的 STEP、DXF、三页 A0 PDF、规格、测量、孔位表、
运行凭据，以及匹配这版参数的 SolidWorks 构建输入（`solidworks-input/build.json` 与参考 STEP）。
同目录另提供完整样例 PDF/DXF/JSON/CSV 便于审阅；`manifest.json` 记录文件与 ZIP 条目的 SHA256。

Linux 真实生成与重解析验证通过。**真实 Windows + SolidWorks 2024 未实测**，
ZIP 不包含 SLDPRT/SLDASM/SLDDRW；STEP 导入不能视为原生特征建模。
原生可编辑零件、装配和工程图请按 [Windows 入口](../../solidworks/README.md) 生成和验收。

这一版包括 220 根管、250 个实体、真实分程截面、连接孔、21 个实体投影/剖面及 21 项测量尺寸。
图纸为工程审阅数据，未完成材料、强度、制造公差、焊接和正式制图审核。
[实测验收报告](../../docs/cooler-v2-acceptance.md) 列出命令、证据和限制。
v1 原始输出仍在相邻 `kerosene_cooler/` 目录保留。
