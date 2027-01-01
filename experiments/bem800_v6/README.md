# BEM800 V6 初审

此目录为历史记录。复现本版需使用提交 e5faee8 的完整源码，当前分支默认入口已恢复主线双管程规格。V7 见 ../bem800_v7/README.md。
基线 0770c65。392 根管中移动 56 个孔，保留每程 98 根。管板改为 75 mm，净长 5050 mm，30 块折流板。挡管、密封条、定距管及紧固件的调整使实体数由 672 变为 700。测试随实体、净尺寸和质量口径更新，继续检查干涉与闭合。香港机本版分组记录合计 535 通过、1 跳过。完整交付包与个人文档另存 Drive。

在本目录按仓库环境执行。使用空的输出目录。补图设计者和单位留空。

    export PYTHONPATH="$(git rev-parse --show-toplevel)"
    mkdir -p drawings proof detail
    python build.py
    python audit.py
    python direct.py BEM800_V6.step
    python mass.py
    python thermal.py > original_flow.txt
    python closed.py > ratings.txt
    python cross.py
    python tolerance.py
    python -c "from autocad.scripts import bem800_gbt_drawing as g;g.generate_bem800_gbt_suite(out_dir=g.Path('drawings'),render_3d=False)"
    python qa.py drawings
    python supp.py
    python sync.py

[制造公差与强度审查](../../docs/bem800-v6.md)记录新几何的抽样结果和待审定工况。不得以图纸自动检查替代压力设备强度审定。
