# M2b · 前管板背面盲孔包络

目标为 b5ab0c81 再生学术模型的前管板实体。六个圆柱是候选螺纹包络，没有生成牙型或认定制造尺寸。保留 M2a 的全部板、槽和贯通孔字段。两份任务与独立合同先于本轮重建固定，测试锁定 SHA256SUMS 及 M2a 字段一致性。

## 固定判据

- seat 使用板底中心为原点，Z=0 为槽侧。Z=75 开口向 −Z，六个 Ø16 平底孔深 25，底面 Z=50。R380 上角度为 0、±26、180、±154 度。合同以坐标独立列出，并与 reference.json 中从整机实际提取的六个圆形底面逐一比对。+X 轴上的孔部分覆盖 T 分支，最薄轴向余厚 45，其他五孔为 50。圆柱扣除体积为 9600π mm³。
- jig 在 M2a 的斜置工装板底面增加三个深 7 的盲孔，中心分别为 (−10,0)、(30,0)、(55,35)，直径 8、6、10。第一个完全投影在反面矩形口袋内，第二个跨越边界，两者最小余厚均为 9。第三个为 13。
- 验收独立识别开口、圆柱壁、封闭底盘和共享边，校验直径、深度、轴向、相对孔距和余厚。按实际裁剪过的槽底面到孔底中心投影点的距离判断是否有重叠。只将已配对的盲孔壁与孔底从待分类面清单剔除，复用 M2a 对其余面、通孔、槽口、槽底和侧壁的检查；原始闭壳、单实体和有符号体积始终来自原 STEP。长度 0.01 mm，轴倾角正弦 1e−7，体积及整件布尔对称差 0.5 mm³。
- 当前每板一个等深孔组、一个口袋。拒绝相切或相交孔、零余厚及贯穿。仅支持单圆柱壁和整圆封闭边，不支持任意分面、锥底、倒角或牙型。共用 build123d/OCP，未做跨内核验收。

## 重放

Python 3.12，采用 main 92cb877 的 requirements.txt。分别在隔离目录或容器运行。参考轨只读取 M0 归档中 SHA-256 为 d32052d1a16673c104aeb6a9545547baff9c63df5b647d01b4a527af78af1395 的再生整机。其来源不是历史原始文件。参考提取结果不能挂载到生成侧。

```bash
set -eu
(cd benchmarks/m2b && sha256sum -c SHA256SUMS)
mkdir -p outputs
out=$(mktemp -d outputs/m2b-XXXXXX)
python -I benchmarks/m2b/extract.py "$M0_STEP" "$out/front.step" > "$out/reference.json"
for k in seat jig; do
  python -m cx_integration.blind_ir benchmarks/m2b/jobs/$k.json "$out/$k.step"
  python -m step_acceptance.blind benchmarks/m2b/contracts/$k.json "$out/$k.step" > "$out/$k.json"
done
python -m benchmarks.m2b.compare benchmarks/m2b/contracts/seat.json "$out/front.step" "$out/seat.step" > "$out/compare.json"
python -m pytest -q tests/test_blind*.py
```

生成容器仅提供 cx_integration 中的 __init__、core、cad_ir、plate_ir、pocket_ir、blind_ir 与 jobs。验收容器只读 step_acceptance、validators/common、contracts 和产物。整件对照额外挂入 compare.py 和参考前管板。两容器禁网。全量和增量结果分别写出，增量先将深度加 0.10，再回到标称深度，此时只应重建 blind。STEP 哈希仅用于对应本次报告，重放以实际几何为准。
