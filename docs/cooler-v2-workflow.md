# 第二轮完善：项目闭环与换热器

这轮同时更新工作流和换热器，没有把“图纸页数”作为完成标准。原始 v1 的 CAD、PDF 和验收记录保留，
后续 v2 交付放在独立目录，便于比较。

## 整个项目的失败与验收机制

原有 `run_requirement.py`、`run_loop.py`、`next_edit.py` 保持入口和重跑门控。
新增每次运行的 `<name>.run.json`：记录 RUNNING/PASS/FAIL、规格 SHA、生成与校验源码 SHA、
产物哈希、错误及失败候选路径。校验器抛异常或返回非错误列表时，均明确失败并写修复说明。
如果规格或相关源码在运行期间改变，结果不被接受。

已有 CAD 在失败编辑后会恢复到之前的字节和时间戳；失败候选单独保存在 `<name>-failed/<id>/`。
首次生成失败时仍保留原来便于检查的行为，不能将其当作通过的 CAD。修复说明的未修改重跑拦截继续有效。
统一验收保存历史日志，只把本轮成功 receipt 中的文件列为已验收，避免混入文件夹内的旧产物。
`package_cooler.py` 会再次检查 receipt、规格/源码和每个产物的 SHA，再生成压缩包和清单；
文件在验收后被修改、native 输入来自其他版本或目标目录已有文件时会拒绝打包。
打包脚本不会生成或假装交付未经真实 SW 执行的原生文件。

SolidWorks 输入 schema 2 绑定规格、源码、参考 STEP 与实际校验 receipt。旧 schema 1 仍可读，
但不会冒充新校验凭据。C# 完成 API/保存/重新打开检查后写 `API_PASS`；Python 重新解析导出文件后，
才写独立的 `native-acceptance.json`。当前 Linux 的输入检查和编译都不是 SW 集成通过。

## 换热器机械与图纸

完整模型保留 220 根管、250 个实体、850 mm 壳体内径和 9000 mm 管长。新增可选参数：

| 参数 | 完整样例值 | 工程属性 |
|---|---|---|
| flange_bolt_count | 32 | 建模假设，未按法兰力学确定数量 |
| flange_bolt_circle | 930 mm | 几何上清除壳体外径并留在法兰外缘以内 |
| flange_bolt_hole | 22 mm | 几何连接孔，未指定螺栓等级、预紧力或压力等级 |

四个主法兰与两块管板共用同一孔阵列，分别验证孔数、位置、轴线和解析体积。
没有这些可选参数时保留无连接孔结构，小样和旧规格可以继续运行。
分程隔板端部改为贴合管箱内壁的圆弧；原矩形直端会留下额外狭小流体区域。
从实际 STEP 截面计算流体拓扑，要求前管箱两个独立分程区域、后管箱一个连通区域，并检查两侧取样点的归属。
因此当前所有换热器输出都标为 v2；旧版 CAD 快照仍保留。
没有为了让图纸看起来完整而自动填入材料、公差、粗糙度或焊接合格值；待定项明确标识。

三张 A0 现在包含 21 个基于实体的视图/剖面：

- 装配外观、穿过管中心行的真实纵剖、前管箱横剖、法兰/管板连接局部剖面和按实体统计的 BOM。
- 管板端视/真实剖面、折流板真实切口轮廓、换热管端部及完整孔位 CSV（含两个管程分组）。
- 壳体、管箱、主法兰、曲面贴合接管、平盖和鞍座的正投影或轴测视图。

线条来自 OCCT 隐藏线投影；剖面轮廓与填充来自 B-rep 平面相交。
样条采用原始曲线上的受控离散，线/圆/圆弧保留相应 DXF 实体。
尺寸使用实际几何坐标和缩放因子，不用固定假文字覆盖尺寸值。

验收会重新导入 STEP，独立计算每个剖面内各零件的截面积，再与 DXF 剖面填充面积比较；
同时检查视图边界、尺寸测量/显示比例、BOM 实体归属和数量、孔位表及连接孔。
删掉填充、篡改尺寸文字或改动孔位，不能仅靠“文件存在”和“三页 A0”通过。

## 热工计算和工程状态

补齐 R=1 的单壳程/双管程温差修正极限，允许合法的 0°C/负摄氏度温度输入，检查布尔假数值。
如有物性依据，可选填 `kerosene_cp_kj_kg_k` 与 `kerosene_cp_source`，程序据此计算热侧负荷和冷热侧差额；
不填时仍只反算所需煤油 cp。记录一个来源字符串不等于已经核实物性。

结果单独列出面积口径、物性、设计压力/强度、差胀、传热/压降与图纸发布等工程复核项。
当前裸露面积仍为 154.126536 m²，比题目名义 155 m² 小 0.564%；需要确认面积口径，不能擅改 9000 mm 管长消除差异。
GB/T 151/150 的完整适用条款、材料与设计工况、平盖/法兰/管板和固定管板差胀仍未完成工程审核。

## 运行

```bash
python scripts/run_requirement.py requirements/assemblies/kerosene_cooler_small.yaml
python scripts/run_requirement.py requirements/assemblies/kerosene_cooler.yaml
python scripts/accept_linux.py --output outputs/acceptance_v2
python scripts/prepare_solidworks.py specs/assemblies/kerosene_cooler.yaml
# CAD-only package; add --bundle <printed build.json> for each matching native input.
python scripts/package_cooler.py outputs/acceptance_v2 outputs/cooler-review-package
```

Windows 继续使用 `solidworks/accept.ps1`，会修改参数后执行第二遍；native 图纸入口补充主要零件视图，
重新打开后检查实际固定状态、剖视定义和模型尺寸是否保留。执行结果仍须真实 SW 2024 验证。
