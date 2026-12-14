# AI Modular Building · 建筑模块化装配

先用两块墙板检查接缝，再把同一套规则用到门窗、连廊和屋盖。

仓库包含一套建筑制作 **Skill** 和两个可单独运行的 Python 工具。先盘点哪些零件可以复用，再计算安装后两个接点的间隙、法线夹角和扭转角。工具只用标准库，无需联网、GPU、AI 账号或建模软件。

![同一墙板放置两次，第一块的右接点和第二块的左接点在 x=2 m 处重合。](docs/joint.svg)

## 快速试拼

使用 Python 3.9 或更新版本，在仓库根目录运行：

```sh
python modular-building-workflow/scripts/validate_kit.py modular-building-workflow/examples/wall-kit.json --stage assemble
```

[示例](modular-building-workflow/examples/wall-kit.json) 只定义一种墙板 `WALL_A`。它宽 2 米、高 3 米、厚 0.3 米，分别放在 X = 0 和 2 米处。两块墙板的接点重合，外法线相反，向上方向一致。预期返回：

| 报告字段 | 示例结果 | 意义 |
| --- | --- | --- |
| `status` | `assembly_contract_passed` | 声明的接点配合通过 |
| `connections[0].gap_m` | `0.0` | 接点间隙为零 |
| `geometry_verified` | `false` | 没有读取实际网格 |

**试一次失败：** 另存示例，将 `wall-02` 矩阵第一行从 `[1,0,0,2]` 改成 `[1,0,0,2.01]`，用新文件重跑。间隙变为 10 mm，超过示例允许的 1 mm。报告包含 `socket gap exceeds tolerance`，退出码为 1。

## 换成自己的项目

1. **盘点。** 参照 [control.json](modular-building-workflow/examples/control.json) 列出资产及实例，运行下方第一条命令。例中一个定义被引用两次，是一个复用候选。
2. **规划。** 复制 [kit.template.json](modular-building-workflow/assets/kit.template.json)，按[接口规范](modular-building-workflow/references/interfaces-and-assembly.md) 填入模块、接点、材质和实例变换。空模板在 `plan` 下返回 `plan_incomplete`，退出码为 0，**不代表装配通过**。
3. **试拼。** 用 `--stage assemble` 验证至少两个实例和一个连接。采用米制、Y 轴向上；实例只允许旋转和平移。需要报告文件时加 `--out report.json`，默认不覆盖已有文件。
4. **复核。** 在建模工具中查看网格是否穿插、门窗是否有真实开口，再做材质和运行检查。脚本不生成模型，也不能代替实物或游戏内验收。

```sh
python modular-building-workflow/scripts/inventory_control.py modular-building-workflow/examples/control.json
python modular-building-workflow/scripts/validate_kit.py modular-building-workflow/assets/kit.template.json --stage plan
python modular-building-workflow/scripts/test_workflow.py
```

可选的 `--check-files` 检查声明的文件是否存在、控制文件的 SHA-256 是否与已填写的值一致。相对路径以 kit 文件所在目录为基准。和 `assemble` 同用时每个模块还需提供 `files.mesh`；本仓库只提供元数据样例，不含网格。

## 作为 Skill 使用

将 [modular-building-workflow](modular-building-workflow/) 整个目录放入支持本地 Skill 的客户端技能目录，保留同级脚本、参考资料和模板。也可以直接阅读 [SKILL.md](modular-building-workflow/SKILL.md)，按步骤操作。

> 使用 $modular-building-workflow，根据一段有两扇窗的走廊列出可复用墙板、窗框和端头。先给出安装基准、接点和试拼清单；没有标注的尺寸留空，暂不生成模型。

[模块任务卡](modular-building-workflow/assets/generation-brief.template.md) · [生成与材质](modular-building-workflow/references/generation-and-lookdev.md) · [验收清单](modular-building-workflow/references/acceptance-and-delivery.md)

## 许可

原创示例代码及配套软件文档采用 [MIT](LICENSE)。此许可不包含游戏美术、世界设定或第三方资产。
