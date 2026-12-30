# 火红按键计时对照

默认的 Windows x64 离线工具把英文火红一次取名的时序转换成 8 字节 EasyCon 报告，用 Rust 在内存里按原时长回放。它只接受本机一代 Switch 的英文火红有档单轮计划。反查和校准仍由 Python 完成。`main.rs` 没有串口输出功能。可选的 `batch.rs` 库可将经过检查的取名段写到调用方独占的串口。

## 可选的串口时钟

在项目根目录的 Windows x64 开发者命令行中构建。默认回放工具、用户的伊机控安装和单片机固件均不需要替换。

```powershell
New-Item -ItemType Directory -Force build | Out-Null
rustc --edition=2024 --test -D warnings tools/tid_clock/batch.rs -o build/batch-tests.exe
if ($LASTEXITCODE) { throw 'compile tests' }
.\build\batch-tests.exe
if ($LASTEXITCODE) { throw 'batch tests' }
rustc --edition=2024 --crate-type=cdylib -C panic=abort -O -D warnings tools/tid_clock/batch.rs -o build/tid_batch.dll
if ($LASTEXITCODE) { throw 'compile DLL' }
Get-FileHash build/tid_batch.dll
```

通过 `tools.tid_clock.native.Engine` 传入本机构建的 DLL 路径与预先核实的 SHA-256。默认由系统分配线程，不修改系统时钟、进程优先级或其他线程。指定 `cpu` 时只临时绑定本次调用线程，最后还原。具体处理器编号需在本机对照，离线计时好并不保证 USB 长尾更短。

- `dry_run` 只用内存。它也检查按下和松开顺序、最小间隔以及超时。
- `probe` 仅发送上键和松开。在确认可以安全按上键的页面中使用。第一个 100 毫秒脉冲用于预热。
- `name` 从已核验的计划提取取名段，包含按键宽度和补按。以捕获到的标题按下时刻 QPC 计数为 `origin` 时，`entry_us` 为 `(ms(t.f1 + 886) + t.begin) * 1000`。`begin_us` 和 `end_us` 是可选的微秒调整。只在原脚本完成菜单、取名提示和身份检查后让 `gate` 回调返回 True。不要把不可信的计划、DLL 或串口句柄交给该接口。

串口必须是调用方已握手的 Windows PySerial 独占连接。不得在控制器的发送线程或其他程序仍持有它时调用。写入使用绝对截止时间。不补发迟到的按下。取消时由另一个线程调用 `cancel()`。异常中止时尝试松键，调用方对任何非零状态或异常都应终止流程并安全收回串口。状态 1 表示参数或时钟原点不合法，2 已取消，3 计时器不可用，4 迟到超过 6 毫秒，5 写入失败，6 兜底松键未确认。若实际断线，应人工检查手柄状态。

每次批处理返回时钟频率、计划时刻、发送前时间与写入完成时间。没有完成的事件保留零值。它们都属于 PC 计时，不能视作游戏实际采样。不要通过该接口发送未经画面核验的整段启动流程。

## 离线回放

离线回放的时间原点为启动游戏的 A。回放从标题键开始，包含新游戏、剧情、性别、姓名导航、补按和松开。HOME、启动游戏本身、识图和后续读卡均在测量范围之外。原来使用 120 计数的 OP 与名义 60 帧的取名坐标分别换算。原稿中的保持时长和所有按键的先后顺序保持不变。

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
- 1 微秒参数步长仅表示配置分辨率。内存写入、串口写入完成、单片机上报、游戏实际收键和目标 TID 命中必须分开验收。硬件接入时每轮都要确认串口独占、视觉前置条件、紧急松键与迟到拒绝。禁止把离线表直接送到设备执行。
