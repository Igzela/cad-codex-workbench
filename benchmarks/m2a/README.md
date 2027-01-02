# M2a · 有向定深口袋

依赖 #48 的 7291f799。输入与合同在候选运行前以 8fc4992 固定，检查脚本分别使用 jobs 和 contracts。不得以测量结果更新合同。材料坐标原点在下表面中心，Y = Z × X，长度单位 mm。每个任务含一个口袋，必须在板内，与每个通孔严格分离。分支只接受局部 ±X，其他方向通过刚性坐标系表达。无圆角、盲孔或制造签审。

## 两个基准

- seat 沿用 M1 的 Ø940 × 75 圆板、392 个 Ø25.4 管孔与 24 个 Ø22 安装孔。局部轴与世界轴一致。自底面 Z=0 向 +Z 切至 5，余厚 70。半径 398 至 430 的环带与 |X|≤6 的纵条、X≥0 且 |Y|≤6 的横条取并，整体限制在外圆内。专用源中两条先裁到 R400，再与环合并，R398 到 R400 的重叠只切一次。完整槽底有一条外环、三个内环。令 r=398、w=6，半条面积 H = w√(r²−w²)+r²asin(w/r)，净面积 π(430²−r²)+3H−2w²。预期体积 35979422.04184339 mm³。
- jig 保留 M1 非对称工装板六孔与 240×160×20 外形，改为斜置。X=(0.6,0.8,0)，Z=(0.48,−0.36,0.8)。从顶面向局部 −Z 切 4，余厚 16。矩形范围 [−25,30] × [−15,12]，面积 1485 mm²，预期体积 750436.1071817179 mm³。

## 参照与验收隔离

在独立目录对 M0 保存的再生整机运行下式，路径指向解压的 STEP。输入哈希必须匹配，重新生成的不同字节不应冒充本次基准。

```bash
python -I benchmarks/m2a/reference.py "$M0_STEP"
```

reference.json 是从 b5ab0c81 再生的整机里直接读取的前管板特征，非历史原件。该参照包含背面六个盲孔包络。M2a 只比对正面槽与 M1 毛坯合同，禁止用整件总体积作相等判据。槽底面积与边界直接取自整机，未使用专用生成器作为候选或验收后备。

生成侧只挂载 jobs 和 cx_integration 中的 __init__、core、cad_ir、plate_ir、pocket_ir。独立验收侧只挂载 contracts、step_acceptance、validators/common 与只读产物。两侧使用独立断网容器，共享 build123d 0.13.0 与 OCP novtk 8.0.1.1.0 技术栈。验收直接读取 STEP 的面、曲线、邻接和法向，分别检查槽口与底边界、岛数、侧壁、深度、余厚、端面、通孔双射及单个有效闭壳。公差沿用 0.01 mm、轴向正弦 1e-7 和 0.5 mm³。非规范拆面可能保守拒绝。

## 复现

仓库根目录、Python 3.12、requirements.txt。下列命令为本地重放，发布时按上面的挂载边界分离执行。

```bash
set -eu
(cd benchmarks/m2a && sha256sum -c SHA256SUMS)
mkdir -p outputs
out=$(mktemp -d outputs/m2a-XXXXXX)
for k in seat jig; do
  python -m cx_integration.pocket_ir benchmarks/m2a/jobs/$k.json "$out/$k.step"
  python -m step_acceptance.pocket benchmarks/m2a/contracts/$k.json "$out/$k.step" > "$out/$k.json"
done
python -m pytest -q tests/test_pocket*.py
```

首测中，闭合圆边在周期接缝的浮点取模导致误报弧段重叠。保留首次报告，闭合边改验整圆周长，跨缝短弧按单周期拆分，未变更输入、公差或 STEP。体积补偿、翻面、转向、错深、漏槽、孔错位与薄膜负例均须失败。口袋编辑时先通过 M1 构建共享缓存前缀，完整图按内容键复用，若前缀未命中则终止。证据包中增量件先增深 0.10，再恢复标称深度后导出，与全量件使用同一合同独立验收。
