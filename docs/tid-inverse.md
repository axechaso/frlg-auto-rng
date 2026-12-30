# 英文火红 TID 反查与校准

### 批量查询

同一 Python 进程调用 `search` 时，第一次查询会为当前身份和固定的公开模型建立反向索引，后续查询复用。索引按 16 位 TID 分桶，保留原始遍历顺序、入口、出口、首字、换页、标题方式和质量分。独立检查能用成对补按的格点，然后用未检查格点的最低可能代价决定何时停止扩展。保留最近两组索引，不向磁盘写身份或存档。外部传入的自定义模型仍走原遍历。

历史卡片、两端校准量和相邻帧判断在每次查询时重新计算。索引只加速候选搜索。一个进程只查一个号码时，首次建表可能比遍历更慢。需要比对或只做一次查询时可传 `indexed=False`。按质量排序得到的第一项不一定是表内误差最小的项，较弱的借用数据需要另外验证。

```python
from automation.tid_inverse.timing import Player
from automation.tid_inverse.search import search

player = Player("A", "female")
for tid in (0, 999, 65535):
    results = search(tid, player, limit=3)
    print(tid, [(c.predicted, c.error(tid), c.origin) for c in results])
```

可选的 [Rust 取名段计时](../tools/tid_clock/README.md) 接收已核验的单轮输入。索引和校准均无需串口、游戏插件或主机读数。

### 标题表与偏帧判断

内置 [XORnado v1.0.1 的英文 Switch 标题 Seed 表](https://github.com/Xenon-Hacks/XORnado/tree/2676313a10a7c02af2e71bee87a5ba235e0803ee/seeds)，保留 [MIT 声明](../automation/tid_inverse/title_data/LICENSE)。离线查询 `python -m automation.tid_inverse.title_seeds firered 2CEE` 可列出该 Seed 的标题轮次、按键类型与设置。表中空项与 0000 分别处理，后期稀疏行和特殊 B 键不自动执行。当前实机采样锚点仅适用于 `ns1-fr-en` 的首轮 Mono / Help 路线，VB 1835 对应索引 110。使用其他设备时，候选中的 Seed 仅作初始假设，禁用这套偏帧推断。

回填时对每条卡片分别检验标题前后一帧、进取名前后 15 帧及确认前后 40 帧。只访问有相应入口和出口数据的格点。两者都是相对于剧情的帧偏移，脚本末键等待的调整量取两者之差。借鉴[双时间点校准方法](https://github.com/Xenon-Hacks/XORnado/blob/v1.0.1/src/template.html#L807-L829)，本项目用独立实现的加权误差模型评估自己的 S/H、默认名、首字、换页及补键记录。权重仅用于排序，未经概率校准。输出 `last_card_fit` 保留前五种解释和候选总数，任何读卡推断都不会成为 `observed_seed`。

偏帧校准按设备、性别、姓名、HOME 及按键路径隔离。最多使用最近 20 张同路径卡片估计偏差方向，多条记录支持才尝试小步调整。若已观测到偏早与偏晚两侧，且有同入口的近目标卡片，优先试两侧之间的毫秒值。该次预估保留参考卡号，不能用目标值代替。单次读卡不识别未知的毫秒误差来源。工具无须连接插件。

命令行带 `--cards` 时，`clock_history` 还会按[公开的多轮校准方法](https://github.com/Xenon-Hacks/XORnado/blob/v1.0.1/src/template.html#L807-L829)独立计算固定标题假设下的偏差。每张卡由本地模型生成取名和确认的候选偏移，偏差超过 480 周期的格点不参与。最佳格点的帧偏移平方和超过 700 时拒用。学习窗口只保留确认偏移在 ±15 帧内的候选，扣除原来已施加的时钟调整，最多累计最近 20 张同路径的有效卡片。在 −10 到 10 的两个整数轴上分别求出均值和标准差。标准差低于 1.5 帧且均值绝对值至少 1 帧时才会产生该轴的校准建议。

`entry_ok` 给出两个绝对时刻的统计量，`delta_frames` 给出变更建议，第二个量已换算成相对等待的变化。`agreement` 分别列出固定标题和允许标题偏一帧两种估计一致的入口偏移、等待偏移，0 代表同意没有偏移，null 代表不能确认。相邻帧探测和两侧时钟插值只采用有一致证据的对应轴。多轮建议能阻止方向相反的联合校时，不会单独下发整帧跳变。该估计使用本地 S/H 表和近似微调量，不能据此宣称实测获得了标题 Seed 或真实按键帧。

两种近目标试探各自保留输入证据。`navigation_frame_probe` 改变从首字导航到移至 OK 的按键时刻，最终确认的 A 不动。`prompt_button_probe` 只把进取名 A 换成 B，入口动作记为 `openB`。该模式只对本机英文火红提示页启用，不预设恒定的周期变化。

`delayed_title_probe` 根据[协测的换 Seed 实验](https://github.com/XiaoyuBook/auto-poke-rng/issues/133#issuecomment-8191638276)单独考虑延后 105 或 210 帧。只从同名、同性别、同设备的有效卡片起算，要求原帧假设有足够支持、相同输入没有冲突，且默认名耗时差能补齐目标。使用本机首轮索引 110、215、320 各自的表值。保留原进取名和确认间隔、导航、补按及保持时间。额外 105 或 210 个游戏帧在母版中对应 210 或 420 个 OP 计数，毫秒微调单独计算。标题是否命中、默认名抽取步数和时间差能否转移均需另行验证。

延后标题的预测落空时，`delayed_clock_probe` 会检查同一身份、设备、HOME 等待和取名时序下是否另有卡片出现相似偏移。只有原卡能重建预测、另一张对照卡也支持试验时，才尝试一次将标题提前 8 毫秒。输入时钟的变化方向无法由 TID 大小确定。程序保持整段取名按键和预报值不变，保留上一轮失误。`op_target_frame` 使用母版的 120 Hz 计数，`op_correction_ms` 是独立的毫秒调整，`title_delay_frames` 使用游戏帧。

作者的[实验说明](https://github.com/Xenon-Hacks/XORnado/blob/v1.0.1/WRITEUP.md)提到用 PC 模拟器计算时序，未提供模拟器。核对其两款[英文 TID 数据](https://github.com/Xenon-Hacks/XORnado/blob/v1.0.1/src/data.json)，每款有 89 个进取名延迟，每个延迟有连续 5,000 个确认点。[计时模板](https://github.com/Xenon-Hacks/XORnado/blob/v1.0.1/src/template.html#L287-L294)中的进取名 B 为 `4140 + d`，确认 A 为 `4388 + d + j`。其中 `d` 取 0–61、85–111，`j` 取 0–4999。这些坐标只用于理解表结构。没有将这些固定男 A 的 TID 或第三方程序导入本项目。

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

- `corrected_sibling` 仅在两种补按都符合相同的相邻帧假设，并且其中一种已在修正后读到接近目标的卡片时，才给另一种试用相同修正。偏帧前后的补按差值可能变化，结果只用于安排验证。
- `title_after_recovery_probe` 要求同一 HOME 时长的两张卡。按相邻帧建议校时后，环形距离从至少 4096 缩小到 33～250 时，保留取名计划，只把标题从 32371 提前到 32363 毫秒试一次。若仍差 251～1024，必须有相同身份、HOME 时长和标题按法下两组不同输入在该标题时刻进入 ±10 的历史。数值是该计划的预期值，无法通过卡片确定真实 Seed。
- 当其他输入、HOME 时长和身份相同，工具会把不同标题按法下的历史号码换算到同一个基准。若换算结果冲突，暂停这一组标题外推。
- `measured_endpoint_probe` 在个人记录达到 4 张时，查找另一对实测入口和出口，试用单端补按。证据依次给出原估值、假设增量、端点、按法、支持数、总数、位置证据、出口是否有不同相位值、是否匹配同一入口余数。出口只匹配总帧数时，至少要求 5 个同向同量的对照且无反例。单独标记的低优先级 `pooled_single_probe` 只处理相差 1 的候选，要求众数唯一，至少有 3 条且占比不低于一半。
- `fresh_neutral_probe` 在至少 4 张个人记录、已试两组以上帧且局部校正无法给出精确估值时，提高新位置无补按精确候选的排序。估值相同不代表已经读到目标号码。
- `neutral_title_probe` 先撤掉出口补按，以另一种标题键测无补按基准。原补按至少要有 5 个同量对照，且不得存在反例。候选只预报基准号码，后续补按要等到实际卡片复核后重新选择。
- 若更换标题键后偏差达到 4096，且相邻帧估算无法给出明确调整，`neutral_clock_probe` 可保留无补按路线，调整一次标题时刻。若两个时刻都明显偏离且结果相距至少 4096，`neutral_clock_midpoint` 可在相同 HOME 时长下试一次两个时刻的中点。TID 数值的方向不代表早晚。
- 对其他位置的同一种补按，只试用唯一众数。并列时跳过，同时缺少两端本位置依据时不把两个外推值相加。已按下的补键包含在实际卡片中，调整另一端时不会重复计算。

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
