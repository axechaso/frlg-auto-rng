# 英文火红 TID 反查与校准

本模块提供离线的候选计算和回填。目标 TID 取 0 到 65535，输出保留五位。姓名使用英文取名页的 75 个字符，长度 1 到 7。大小写、性别和设备标识都参与历史分组。执行命令时请使用已有项目的 Python 环境。

```powershell
python -m automation.tid_inverse --tid 54321 --gender male --name A --limit 3
python -m automation.tid_inverse --tid 00999 --gender female --name Rain --device livingroom
python -m automation.tid_inverse --gender male --name A --coverage
python -m automation.tid_inverse.evaluate
```

## 如何读候选

- `estimated` 和 `estimated_error` 是条件估计。误差为估计值减去目标的模 65536 有符号差。误差为零只说明算式相等。没有新的实机结果时，`verified_run` 始终为假。
- `timing.f1`、`timing.f2`、`timing.letter` 为游戏帧。伊机控内部计数是前两项的两倍。标题以启动 A 为基准，单位毫秒。入口、姓名、末段按键均以取名入口 A 为零点，依次为按下时刻、键名、保持时间。末段已含 `end` 修正。
- `conditional_seed` 是按标题键方式推测的值。原版主机没有读内存，`observed_seed` 为空。本机优先比较长 A、短 A、START 三种输入，暂按 2CEE、2CDA、2CDB 和 k=1239 建模。其中后两项只作为待核对的假设。协测的五种 Seed 和 k=1240 只用于另一套数据回放。
- 基础值为 `(18752 × F2 + H[F1+F2] − S[F1] + 默认名差值 + 换页项) mod 65536`。默认名差值使用随机默认名长度与取余路径的耗时差。异常抽取路径缺少时序依据时跳过。输入姓名不同于随机默认名。
- S 和 H 优先使用公开实测表。出口按 F1 mod 8、F1+F2 和 L 区分，缺失时降级到合并表或曲线。换页按实际 SELECT 次数计，命中条件时的 1972 只作近似。额外换页在输入完姓名并移至 OK 之后安排。较长的路径可能需要外部窗口 `H_other_usb`，这些是三个本地 USB 测量的相对位置估计，置信度较低。
- 排序是本项目自行实现的启发式评分。优先选择可信的同机卡片、匹配的补按对照、可重组的入口和出口。明确区分跨位置试探和同位置实测。不以 61 帧重复或固定的 L 余数过滤。没有精确候选时返回相近参数。
- `card_contrast` 的 `evidence` 包含来源及假设差值。相同按法曾产生多个差值时保留各值的频数。尝试其中一个分支不会把假设写成已验证结论。大偏差根据相邻帧模型检验输入偏移，不把 TID 差直接当作毫秒数。冲突测量不会进入确定的微调表。
- `coverage` 的 distinct 只统计基础候选能估计出的不同号码。它不包括所有补按组合，也不代表首次成功率。高度频繁换页的长姓名会压缩可用时间，覆盖相应降低。

## 跨轮校准

历史按同一设备、姓名和性别筛选，按执行顺序传入。首轮可以留空。只记录双读一致、已核对身份且时序通过的实际卡片。超时、识别失败和带剧情时序警告的轮次另计，不能用来学习补按效果。

- `card_neighbor_neutral` 在大偏差时检查附近的整帧组合，去掉效果未知的补按再比较。只有最接近的组合明显优于次选时才试调取名或末键。估值是未计入补按的基准值。
- `timing.story` 是新游戏菜单和后续剧情共用的毫秒修正。可选 0、±3、±6，旧记录缺省为 0。它不改变标题、取名或末段基点。输出的 `menu_after_title_ms` 和 `guide_after_title_ms` 是相对标题的计划时刻。
- `menu_clock_probe`、`menu_clock_midpoint` 和 `menu_clock_recheck` 是菜单试探。显示的估值沿用比较卡号，不能视为对未测菜单时刻的预测。首张卡片偏离较大时，最多原样复核一次。
- `local_control_box` 尝试用同一 HOME 和同一时序的三张卡重组入口、出口。证据包括相对目标的误差范围、排除数、总组合数及样本来源。组合间可共享卡片，不是独立样本。
- `control_transfer` 在相同帧参数和身份下试用其他卡片中测得的单端变化，也允许撤销已有补按。证据末项依次标记对照间 HOME 不同、与目标卡的 HOME 不同、末段时差不同、剧情时差不同、另一端按法不同。任何一项不同都会降低优先级。

这些选择只使用用户传入的可见卡片、执行计划及内置模型。校准时无需接入主机内存。公开程序输出候选，实际执行及截图验收由本机工具完成。

## 离线回填

可用 `--cards 文件.jsonl` 提供逐行 JSON 格式的历史。每行需要同一设备的实际读数，`timing` 为此前候选中的完整同名对象。下面是字段说明，用于说明格式的号码不代表实测结果。

```json
{"device":"example","name":"A","gender":"male","timing":{"f1":2800,"f2":430,"letter":90},"reads":["12345","12345"],"visual":{"name":"A","gender":"male","card":"12345"},"complete":true,"settings_ok":true,"timing_ok":true,"source":"example-only","home_ms":1200}
```

文件由调用方核对后提供。离线工具会拒绝缺少读数、复读不一致或标为模拟的记录。设备、姓名和性别不同的记录不参与本次计算。历史可跨目标复用。这个文件只影响计算，不能触发执行。

## 数据来源和验证

- [协测原始数据](https://github.com/XiaoyuBook/auto-poke-rng/issues/133)提供 136 个开始点、136 个结束点和 551 条操作。
- [公开的逐帧预测曲线](https://github.com/XiaoyuBook/auto-poke-rng/issues/133#issuecomment-8174352559)包含 F1 2673–2973 和合计帧 3060–3359。使用公开计算结果，不重演音频引擎。
- [换页与两端微调](https://github.com/axechaso/FRLG-TIDFinder/issues/2#issuecomment-8148862572)、[首字时机反例](https://github.com/axechaso/FRLG-TIDFinder/issues/2#issuecomment-8169136312)、[多 Seed 和第五批逐轮数据](https://github.com/axechaso/FRLG-TIDFinder/issues/3)。
- 离线求解只加载 `curves.json`。第五批 14 条存放于独立的 `cohort.json`，只在验证时读取。两份文件均校验摘要。如需复核来源，运行 `python -m automation.tid_inverse.snapshot 新目录`，用 GitHub CLI 获取公开数值并与当前文件比较。更新不会覆盖原记录。

验证入口分开计算三项。基础点按整对帧位置留出，使用其他三点推第四点。补按时允许知道同位置的无补按实测，整组位置从差值训练中删除。没有对照或差值证据的条目单列。第五批固定使用原记录的输入方案，比较曲线和加入实测表后的离线预测，不能由此推出重新自主选点的成功率。协测未公开的排序实现和隐藏答案没有纳入。
