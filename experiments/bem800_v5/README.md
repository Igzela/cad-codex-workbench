# BEM800 V5 初审

基线 a2c7e4c。392 根管中移动 56 个孔，保留每程 98 根。管板改为 50 mm，净长 4400 mm，26 块折流板。挡管、密封条、定距管及紧固件的调整使实体数由 635 变为 672。测试随实体、净尺寸和质量口径更新，继续检查干涉与闭合。香港机本版分组记录合计 535 通过、1 跳过。完整交付包与个人文档另存 Drive。

在本目录按仓库环境执行。使用空的输出目录。补图设计者和单位留空。

    export PYTHONPATH="$(git rev-parse --show-toplevel)"
    mkdir -p drawings proof detail
    python build.py
    python audit.py
    python thermal.py > ratings.txt
    python closed.py
    python cross.py
    python tolerance.py
    python -c "from autocad.scripts import bem800_gbt_drawing as g;g.generate_bem800_gbt_suite(out_dir=g.Path('drawings'),render_3d=False)"
    python qa.py drawings
    python supp.py
    python sync.py

[制造公差与强度审查](../../docs/bem800-v5.md)记录未通过的边界。候选方案尚未写入几何。不得以图纸自动检查替代压力设备强度审定。
