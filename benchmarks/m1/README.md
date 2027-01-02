# M1 · 贯通孔毛坯与工装板

本目录是研究用冻结基准。圆板仅覆盖开通孔后的毛坯，尚未加工环形座、T 形槽或拉杆盲孔。不得当作完整前管板、正式孔图或制造批准。没有用整机体积去验证毛坯。

## 冻结与独立性

- 参考提交为 `b5ab0c8161d77b1bd86296213baa63f02e25edde`。source 原样保留 experiments/bem800_v7 的 YAML、tube_map.csv 及 moved56.csv。输入 jobs/blank.json 从该 CSV 的 392 个中心及 YAML 尺寸展开。24 个 Ø22 孔使用半径 445 和半节距偏移。392 个 Ø25.4 孔来自 Ø25 加 0.4 间隙。通孔图案未经制造签审。
- 独立合同 contracts/blank.json 在冻结时按 cadquery/scripts/bem800.py 第 337 行附近的 98 对常量作四象限展开，不执行该模块。用不同的枚举顺序与 CSV 按坐标、管程对照，验证 4×98 和 56 条迁移记录。螺栓相位按 7.5° + 15° × i 计算。合同固定后验收只解析静态数据。输入和合同共同依赖同一学术设计，不能发现设计依据自身的系统性错误。
- fixture 为自定义简化工装板，240×160×20，4 个安装孔加两个偏置异径定位孔。局部 X 指向世界 Y，局部 Z 指向世界 X，底面原点为 (31, −8, 52)。两个样件的坐标均以底面中心为基准，Y = Z × X，按局部 +Z 拉伸，孔表每行是 [x, y, 直径]，长度均为 mm。
- 生成器只需 jobs 中的单个 JSON。验收只需对应的独立合同和实际 STEP。旧专用生成器及其验证器不得进入任一环境。两方都使用 OCP，尚无跨内核证明。
- 每项必检。单个有效实体、单闭壳、无游离拓扑、轮廓与端面、厚度、孔位及直径误差各不超过 0.01 mm，轴夹角正弦不超过 1e-7，体积误差不超过 0.5 mm³。每个孔壁必须同时邻接两端整圆边，匹配必须唯一且穷尽。拆分圆柱面或圆边不在本版兼容范围。体积由外轮廓面积减各圆面积后乘厚度独立计算，圆板为 36466897.522930615 mm³。
- SHA256SUMS 固定三份来源、两份任务与两份合同，check.py 固定清单摘要。改动合同必须提交独立评审、改动理由和前版本证据。check.py 仅对受信本地报告查新，不能证明外部报告真实。每次接收新 STEP 均须重新测量。任何非零退出、错误、未测、失配都阻止通过。

## 在仓库根目录复现

使用 Python 3.12 和 requirements.txt。若 uv 拒绝被撤回的间接依赖，本次隔离复现实测显式固定 cadquery-ocp-proxy==8.0.1.1.0，与主线指定的 novtk 同版本。两者在索引中均标有新版本许可修正。环境未随代码分发，升级须另开兼容和许可复核。

```bash
set -eu
(cd benchmarks/m1 && sha256sum -c SHA256SUMS)
mkdir -p outputs
out=$(mktemp -d outputs/m1-XXXXXX)
for name in blank fixture; do
  python -m cx_integration.plate_ir benchmarks/m1/jobs/$name.json "$out/$name.step"
  python -m step_acceptance.plate benchmarks/m1/contracts/$name.json "$out/$name.step" > "$out/$name.json"
  python benchmarks/m1/check.py "$name" "$out/$name.step" "$out/$name.json"
done
python -m pytest -q tests/test_plate_ir.py tests/test_plate_adversarial.py tests/test_plate_benchmarks.py
```

导出使用同文件系统硬链接，已有产物不会被覆盖。每次使用新目录。STEP 包含文件头等非几何信息，哈希只用于绑定当次报告。重建等价性按几何合同衡量。

自动测试使用不同临时目录和进程。发布复验进一步使用两个无网络容器，根文件系统只读，只挂入受信 Python 运行时及依赖。生成容器只提供 cx_integration 的 __init__.py、core.py、cad_ir.py、plate_ir.py、jobs 与新的空输出目录。验收容器只提供 step_acceptance、validators/common、contracts 与只读的生成产物。不得挂入整仓、其他生成器、参考 STEP 或其缓存。任何一方缺省回退到旧生成器都应失败。

## 单独再生整机参照

此步骤独立于前面的 M1 任务，使用单独的 detached worktree 和空目录。在已取得指定 SHA 的克隆中运行。只读保留旧代码。原验证器依赖专用模型，仅作历史回归。

```bash
set -eu
dir=$(mktemp -d)
git worktree add --detach "$dir/ref" b5ab0c8161d77b1bd86296213baa63f02e25edde
mkdir "$dir/run"
cp "$dir/ref"/experiments/bem800_v7/*.csv "$dir/run/"
cd "$dir/run"
PYTHONPATH="$dir/ref" python "$dir/ref/experiments/bem800_v7/build.py"
sha256sum BEM800_V7.step verified.json
python - <<'PY'
import json
from pathlib import Path
result = json.loads(Path("verified.json").read_text())
brep, report = result["brep"], result["report"]
assert brep["passed"] and brep["solids_count"] == 700
assert not report["errors"] and not report["clashes"]
assert report["interference_volume_mm3"] == 0
assert abs(report["steel_mass_kg"] - 5709.16) <= 0.1
PY
```

再次生成的文件必须标为重生成参考件。不得用新文件覆盖原件或宣称字节与历史原件相同。
