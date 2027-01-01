# STEP 三视图与上游工具包

在仓库根目录运行。仅用于生成审图稿，尺寸、公差和工艺要求仍需工程人员确认。

## 原生快速预览

```sh
python scripts/three_view.py portfolio/housing_v1.step
```

默认用仓库已安装的 build123d 和 OCCT 生成第一角投影。俯视图放在主视图下方，左视图放在右侧。可见线和隐藏线分层，附长、宽、高三个可编辑外形尺寸。以实测包围盒复核 DXF 各视图的位置与范围，误差上限 0.05 mm。仅有外形尺寸，复杂零件可改用下面的模式。

## 上游报价和专业出图

适配 [step-three-view-toolkit 源码版](https://github.com/wyhqyhyyzyq/step-three-view-toolkit/tree/ca50f5b3750b3d9688c896c91c99272a688eea70) 的 v3.0.2 CLI。使用你信任的本地副本，安装前审查第三方代码和依赖许可。仓库不打包上游源码、字体或其他二进制文件。上游与本仓库需要不同版本的 OCP 和 ezdxf，必须分开安装。下列 PowerShell 示例假定本仓库已按 README 安装。

```powershell
git clone https://github.com/wyhqyhyyzyq/step-three-view-toolkit.git ../three-view-upstream
git -C ../three-view-upstream checkout --detach ca50f5b3750b3d9688c896c91c99272a688eea70
py -3.12 -m venv ../three-view-env
$engine = "../three-view-env/Scripts/python.exe"
& $engine -m pip install -r ../three-view-upstream/mcp/cad-three-view/requirements-cli.txt
python scripts/three_view.py portfolio/housing_v1.step --toolkit ../three-view-upstream --python $engine --mode quote
python scripts/three_view.py portfolio/housing_v1.step --toolkit ../three-view-upstream --python $engine --mode professional --assist
```

报价模式用于询价，专业模式用于零件审图。可加 `--assist` 请求上游自动补排与补剖。只接收 STEP/STP，未接入 SLDPRT 转换、V4 独立预览包或原生 DWG。工具包以当前用户权限运行，独立解释器只隔离依赖。

## 验收与追溯

每次新建 `outputs/three_view/run-*`，可用 `--out` 更改父目录。源件复制为 model.step。先执行 R08 静态检查，再生成图纸。外部模式调用上游只读复核，核对源文件与审图报告摘要、每页文件和哈希。上游原始文件留在本次子目录 output/auto-*，包括 sheet.dxf、sheet.pdf、sheet.png、review.json 以及生成的附页。所有出图模式均以 R07 逐页复核 DXF。

打开 workbench.json 查看本次路径、未覆盖项与状态。退出码 0 表示图稿可进入人工复核，仍要检查 coverage_gaps、warnings 和未标注孔。退出码 1 表示生成、完整性或图面检查失败，保留日志与图稿供诊断。STEP 静态检查无法证明实体尺寸符合设计，外部模型的独立尺寸验收仍使用 `scripts/verify_step.py` 和单独编写的验收契约。
