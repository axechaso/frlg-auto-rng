# 火红按键计时对照

这个 Windows x64 离线工具把英文火红一次取名的时序转换成 8 字节 EasyCon 报告，用 Rust 在内存里按原时长回放。它只接受本机一代 Switch 的英文火红有档单轮计划。反查和校准仍由 Python 完成。此工具没有串口输出、读卡、存档或主机控制功能。

时间原点为启动游戏的 A。回放从标题键开始，包含新游戏、剧情、性别、姓名导航、补按和松开。HOME、启动游戏本身、识图和后续读卡均在测量范围之外。原来使用 120 计数的 OP 与名义 60 帧的取名坐标分别换算。原稿中的保持时长和所有按键的先后顺序保持不变。

## 在仓库根目录运行

需要 Python 3.10 以上、Windows 高分辨率计时器和支持 2024 edition 的 MSVC 版 Rust 编译器。下面使用 PowerShell 7。将 `$project` 指向同一轮已生成的 `execution` 目录，里面应有 `main.ecs` 和 `plan.json`。

```powershell
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force build | Out-Null
rustc --edition=2024 --test tools/tid_clock/main.rs -o build/clock-tests.exe
if ($LASTEXITCODE) { throw 'compile tests' }
.\build\clock-tests.exe
if ($LASTEXITCODE) { throw 'clock tests' }
rustc --edition=2024 -O tools/tid_clock/main.rs -o build/tid-clock.exe
if ($LASTEXITCODE) { throw 'compile worker' }
python tools/tid_clock/compile_plan.py $project | Set-Content -Encoding ascii build/plan.tsv
if ($LASTEXITCODE) { throw 'invalid plan' }
Get-Content build/plan.tsv | .\build\tid-clock.exe 3500 > build/trace.csv
if ($LASTEXITCODE) { throw 'failed replay' }
python tools/tid_clock/score_trace.py build/plan.tsv build/trace.csv
```

原工程的计划和脚本只读。额外的 `--op-us`、`--begin-us`、`--end-us` 均为有符号的整数微秒，范围从 −999 至 999，默认值为零。它们依次移动标题和后续按键、取名和后续按键、末 A 和出口补按。每次实验要同时保留原始计划、偏移和结果。最小报告间隔设为 30 毫秒。该限制是为了兼容本仓库的 Python 控制器。

## 核验口径

先检查工程声明的脚本摘要、OP 换算、两处命名基点和全部按键标记。标记相符只说明计划一致，无法证明脚本实际经过每个分支。Rust 一次读完整张表，用同一 QPC 原点计算绝对截止时间。可等待计时器负责长等待，最后一段自旋，参数 3500 表示计划提前 3500 微秒唤醒。自旋时间越长，处理器占用通常越高。整个回放期间不打印日志，保留所有超时。

- `due` 是计划时刻，`wake` 是最后一次系统等待返回时刻，`enter` 和 `exit` 是写入内存前后读到的计数。各列均使用同一性能计数器，`freq` 为每秒计数。
- 以 `enter − due` 的第 99 百分位和超过 6 毫秒的次数为主要指标。同时查看最慢一次和按键保持时长的绝对误差。分位数采用向上取整的秩次。对比时固定顺序、间隔、样本数和负载，交替运行多个批次。
- 1 微秒参数步长仅表示配置分辨率。内存写入、串口写入完成、单片机上报、游戏实际收键和目标 TID 命中必须分开验收。硬件接入还需解决串口独占、视觉前置条件、紧急松键与迟到拒绝。禁止把离线表直接送到设备执行。
