# AGENTS.md · 影之刃零语音 Mod 构建指南 (AI Agent 必读)

本文档专为在本项目中执行任务的 **AI Coding Agent（Claude / Cursor / Windsurf / Pi / Cline / Aider 等）** 编写。

> 本项目的使用者多为**非程序员**，依赖 AI 完成全部操作。
> 因此本文档的核心目的不是"教你怎么做"，而是**约束你不要编**。
> 你编造的路径、参数、数字，用户无法核实，会直接导致数小时返工。

当用户要求"制作新角色语音包""批量生成音色""改语音""重构 Mod"时，必须先读完本文档第零节与第四节。

---

## 0️⃣ 第零节 · 反幻觉铁律（最高优先级，违反即为任务失败）

### 0.1 禁止编造四类内容

| 禁止编造 | 为什么致命 | 正确做法 |
|:---|:---|:---|
| **脚本参数** | 用户照抄即报错，且不知错在哪 | 先 `rg -n "add_argument" tools/build_mod_from_voicebank.py`，确认参数存在再写命令 |
| **文件路径** | 写了不存在的路径，用户以为文件丢了 | 先 `Get-ChildItem` 或 `Test-Path` 确认，再写进文档或命令 |
| **数字**（槽位数/条数/时长/体积） | 用户会拿去做决策 | 从 `work/metadata/*.json` 或 `ffprobe` 实测取数，不凭记忆 |
| **"已完成"结论** | 用户以为做完了，实际没有 | 先 `Get-ChildItem release/`、`git status`、数文件，再下结论 |

**已发生过的真实事故**（必读，避免重犯）：
- 曾写 `battle_tts_select.py --character my_hero`，该脚本**根本没有 `--character` 参数**，实际需要 4 个必填参数，`--pick` 可选；
- 曾写 fill 脚本读 `voice_bank/_refs/pools/`，实际硬编码读 `.tmp/ns_out` 等**本地私有目录**，克隆者根本没有；
- 曾写词表有 `nu`/`mu` 键，实际 `EXPRESSIONS` 只有 9 个键，`nu`/`mu` **不存在**；
- 曾凭"release 里应该有战斗包"的假设，在文档写下**"剧情语音未生成"**，实际早已交付 837 条。

### 0.2 不确定就说不确定

- 无法核实的事，明确标注"**未验证**"，不要用推断填充；
- 不要把"应该可以"写成"可以"；
- 命令没实际跑过，就不要说"已验证通过"；
- 区分三种状态：**代码已写** / **单测通过** / **真实跑通**，不得混用。

### 0.3 结论必须来自实际检查

在写下任何关于项目状态的话之前，先执行对应检查：

```powershell
Get-ChildItem release/
$character = Read-Host '角色标识'
Get-ChildItem -LiteralPath "voice_bank/$character/battle" -Directory
git status --short
git log --oneline -5
```

### 0.4 遵守"两击换路"（Two-Strike Rule）

同一命令、同一修改、同一报错**连续失败两次**，必须停下分析根因并换方案。
禁止在同一失败路径上反复微调重试。

---

## 🏛️ 一、项目底层音频架构与核心机制

1. **游戏运行环境**：
   - 游戏：《影之刃零》（Phantom Blade Zero）；
   - 引擎：虚幻引擎 5.7（UE 5.7.4）；
   - 音频中间件：Audiokinetic Wwise **2024.1.9**（Vorbis 编码）；
     ⚠️ 版本必须严格匹配，否则 bank version 154 对不上会被拒；
   - 资源容器：虚幻原生 **IoStore 格式**（`.pak` + `.ucas` + `.utoc` 三件套，必须同名同目录）。

2. **语音包选择与共享容器**
   - `VO_CN.ubulk` 同时包含战斗和剧情媒体。IoStore 按同名文件覆盖，不能合并两个包中的局部替换。
   - **只安装一套**。保留战斗原声选 `plot`，只换战斗选 `battle`，剧情和战斗都换选 `plotbattle`。中文和日文也只能选一种。
   - `plot` 即使发现战斗 WEM 也不会注入。`plotbattle` 读取 `work/<角色标识>/battle/wem/`，缺少素材会报错。
   - 同时维护中日文纯剧情包和合一包时，剧情更新后分别构建并校验四个目录，见[剧情语音第六节](docs/03-事件参考/剧情语音.md)。

---

## 📂 二、语音资产母本规范

项目所有语音事件均以 `voice_bank/_template/` 为唯一标准事实来源：

1. **全剧情台词对照表（837 条）**：
   - 文件：`voice_bank/_template/plot_manifest.json`（及 `.csv`）；
   - 字段：
     - `event_name`：Wwise 事件唯一标识（如 `Vo_Plot_2D_Animation1_Hun_1_HuaWaiYin`）；
     - `target_duration_sec`：官方原版时长（用于语速对齐与防截断）；
     - `zh_text` / `ja_text`：中文正式台词 / 官方日文字幕对齐文本；
     - `is_dialogue`：`对白`（需 TTS 合成）或 `动作呼喊/喘息`（过场发力音）；
     - 23 条中文为空的主事件里，纯非对白动作生成同时长绝对零静音，`Vo_Plot_End_Seqs021_Hun` 混有对白，必须手工重建。另有 8 条缺日文字幕，传 `--ja-translations` 译文表或准备好对应 WAV。详见[剧情语音](docs/03-事件参考/剧情语音.md)第五、六节。

2. **战斗动作发音规范表（35 分类 / 269 哈希槽位）**：
   - 文件：`voice_bank/_template/battle_manifest.json`（及 `.csv`）；
   - **唯一权威来源是 `work/metadata/battle_hash_map.json`**（打包器实际读取），
     `battle_manifest.json` 由它派生，仅作人类可读说明；
   - **数量口径（务必区分，勿混淆）**：

     | 数字 | 含义 | 维度 |
     |---:|:---|:---|
     | **42** | 事件总数（`work/metadata/events/` 下 42 份事件定义，原版音频按需提取） | 磁盘 |
     | **35** | 游戏内**有发声槽位**的分类数 | 打包 |
     | **269** | 战斗哈希槽位总数（决定实际换掉多少条声音） | 打包 |
     | **289** | 中文媒体引用次数，含跨事件重复引用，详见[原版分类](docs/03-事件参考/事件总览.md#为什么媒体数和槽位数不同) | 资产 |
     | **837** | 剧情台词条数（与战斗无关） | 剧情 |

   - 其余 7 个目录（`HuXi_Fast`、`HuXi_Slow`、`Burp_BiXian`、`JinGu_Fly`、`JinGu_Pre`、
     `JinGu_Long_Stop`、`ZhongZhuan_01`）无独立哈希槽位。
     其中 4 个**与他人共享媒体**，音频仍会通过共享分类生效（详见 `docs/03-事件参考/事件ID与哈希.md`）。
   - 核心分类槽位数：`BiQi_01_DuanCu`（**68**）、`Hurt`（15）、`Hurt_Heavy_Mix`（12）、
     `Break`（11）、`Charge_Release_Heavy`（11）……共 35 类。

---

## 🚀 三、从准备到交付

统一使用 PowerShell 7（`pwsh`），从项目根目录执行命令。先用 `$PSVersionTable.PSVersion` 确认当前会话版本。每次新开会话都要在该会话中重新加载所需的 `env.ps1`。先读本文件第四、五节和[完整制作指南](docs/01-快速开始/用自己的音色制作语音包.md)。每次只做指定角色、语言和包型。角色标识来自用户或既有素材目录，不在脚本中写死角色。

### 1. 准备与自检

- 从 `env.example.ps1` 创建本机 `env.ps1`，已有文件不得覆盖。运行 `. .\env.ps1`。始终用 `& $PbzPython`、`& $PbzDotnet` 调用所选解释器。
- 用 .NET 10 编译 `PbzExtract`，剧情和合一另编译 `manifestgen`。战斗参考、过场及 RVC 取材需要自备 vgmstream。环境检查与实际生成分别验证。
- 运行 `extract_originals.py` 时按目标选择 `--battle-only`、`--plot-only` 或 `--all`。先 `--dry-run`，提取后 `--check-only`。剧情补充单句加 `--include-extra`。战斗提取要包括受创类原版 WAV。按原始路径去重后战斗 9、主剧情 776、合计 784 个基础容器。`Snort` 在 `VO_CN`，不能再要求独立文件。

### 2. 准备音色

- 按[战斗语音制作](docs/01-快速开始/战斗语音制作.md)先列任务。按 Hash 读取时长和容量，区分原版总长、估计发声和候选听感。先试单槽再批量，避免用不同语言的媒体混填。换声工具可自选，`battle_vc.py` 只生成候选，收到用户试听结论后再归档。
- 先查[原版战斗语音分类](docs/03-事件参考/事件总览.md)和槽位表。用户的录音分类只用于本次选材，未经明确授权，不将私人素材的文件名、台词、分配表或制作数据写进公开教程。用 `--sort usage` 按分类静态引用安排连招试听，`static_percent` 同类只计一次，另测受击、重伤和破防。经用户允许可按动作和时长混用素材。长槽放台词前按 Hash 查所有引用事件的 `MaximumDuration`，取最短参考时长。超过参考值 1 毫秒以上会提醒，保留完整句子并进游戏确认尾音，转码后再验容量。
- 分批制作时按 `event + slot + hash` 记录来源、选段、调速、台词及确认版本。续做前对照用户认可的试听版与实际归档，遇到冲突先保护旧文件。把新增短音、受击和台词分组串听。用 vgmstream 解码本轮 WEM 复核，分别报告实际替换数和校验数，不能用容量通过或静态引用比例推断实战听感。
- 已有录音可直接按[模板](voice_bank/_template/README.md)归档。战斗用 48 kHz 单声道 PCM 16 位，逐分类核对文件数与槽位数。按文件名排序，逐类多余或缺少文件都会中止打包。在 `tasks.csv` 填好试听通过的 `candidate` 后用 `battle_archive.py --character <角色标识> --tasks <清单路径>` 预览，确认后加 `--write` 仅补缺。
- 用户可以自选 TTS。先确认用户指定的工具、模型、语种和音色，不能按语言固定服务商。剧情和战斗均支持 `--backend custom --adapter`。按[接口说明](docs/01-快速开始/用自己的音色制作语音包.md#接入自己的语音工具)核实所选工具的真实参数及输出，适配器只负责合成，复用已有批处理与检查。仅加载可信脚本。不要擅自切换服务、上传数据、付费或用默认声音代替指定音色。
- 战斗使用内置 VoxCPM 时 `--ref-audio` 必填，自定义工具按其实际能力传参。内置表达式只覆盖部分分类，`--lang` 不会翻译台词。`battle_tts_select.py` 按组筛选，不能传 `--character`。缺气流音可从获授权的剧情素材切片，默认输出到 `work/<角色标识>/battle_slices/batch_*/` 试听。候选筛选只取本轮 `--out` 下的新批次，数量不足时停止。旧 fill 脚本依赖额外素材池，不作为新用户入口。
- RVC 只处理可合法修改的素材。按游戏事件、中文媒体的序号和 Hash 核对，Wwise Vorbis 必须用 vgmstream 解码。外部 RVC 用独立运行环境，先确认其 `infer.cli` 参数。换音后在副本上用 `normalize_sr.py` 对齐采样率，极短音逐条试听。
- 剧情先用 `--start-id` 和 `--end-id` 限定一条。选 VoxCPM 2 时复用 Web 服务，单实例串行，`--ref-text` 传台词内容。选 Fish Audio 时使用已授权的音色 ID。独白按原轨中每句话的位置排布，保音高加速最多 1.2 倍，超时缩短措辞重做，不截句。
- 主剧情、额外单句、过场分别检查。新切片须重建共享预读表，更新过场后先运行 `build_cutscene_voice.py`，再重新构建每种目标包。操作细节见[剧情语音](docs/03-事件参考/剧情语音.md)。

### 3. 检查后打包

严禁为制作单个角色修改底层打包代码。先备份需要保留的既有成品，封装读回通过后才替换对应发布目录。合一包缺少战斗指纹记录时重建战斗，旧过场报告缺少指纹时重建切片。按[快速开始](docs/01-快速开始/快速开始.md)执行下列顺序。

1. `check_env.ps1 -Type` 选择目标包型。`check_assets.py` 与 `build_mod_from_voicebank.py` 使用一致的 `--character`、`--type` 和剧情 `--lang`，检查出现错误时先解决。
2. 战斗 `battle` 先同步 WAV、对齐采样率，再处理响度，转码、校验容量、注入和封装。纯剧情 `plot` 不需要战斗 WEM，另校验主清单覆盖、原版指纹、容量和预读。
3. 首次制作 `plotbattle` 或更新战斗时先检查并构建同角色 `battle`。每次构建只更新一个 `release/` 子目录。中日版本和包型分别构建、分别校验。
4. 安装只选[一套](release/README.md)，日文也使用游戏的中文语音槽位。未获要求不修改游戏目录。

---

## 🛑 四、铁律与避坑守则（Strict Guardrails）

1. **严禁硬编码角色名**：
   - 不要在 `tools/*.py` 中写死任何具体角色名；
   - 所有角色标识统一由 `--character` 参数透传；argparse 默认值用中性占位符 `default`（“未指定”的哨兵值，不是具体角色）；
   - 文档与命令示例一律写占位符 `<角色标识>`，不得把某个具体角色当默认。

2. **单一事实环境配置**：
   - 本机路径依赖**唯一**来自 `env.ps1`（模板 `env.example.ps1`）；
   - 不得创建多余配置文件（如已废弃的 `config.json`），严禁让用户配置两遍；
   - RVC 换声示例按 `env.example.ps1` 的 `PBZ_RVC_*` 变量在本机 `env.ps1` 配置，其他换声工具按需接入。

3. **改音频前必须先备份**：
   - `voice_bank/*` 在 `.gitignore` 中，**没有版本控制兜底**，备份是唯一保险；
   - 备份文件名**必须带完整分类名**（如 `SFX_Combat_VO_Hun_Burp__000.wav`），
     不能只用 `000.wav` 这种裸名——不同分类会**互相覆盖**，导致备份失效；
   - 严禁无备份直接覆盖用户已确认的音频。

4. **容量适配：发声长度对齐原版发声，不是总时长**：
   - 原版多为「**极短发声 + 大段纯静音**」（如 `Burp#2` 总长 1.944s 但发声仅 0.400s）；
   - 若把发声填满整段，信息量大数倍，**可能超容量，构建中断**；
   - 补静音必须用**绝对零**（`np.zeros`），带残余噪声会被 Vorbis 编码成真实数据；
   - 容量仍不足时用 `ffmpeg -filter:a "atempo=1.2"` 做**保音高**倍速（保守建议值；战斗 fill 脚本内置上限为 **1.3x**，见 `MAX_SPEED` / `MAX_SLOW`）；
   - **禁止**用 `resample_poly` 直接缩放时长（会连音高音色一起改，听感毁掉）；
   - 测容量必须以**响度增强后的文件**为准（编码体积会变大）；
   - 容量余量至少留 **150~250 字节**。

5. **采样率必须对齐 48000 Hz**：
   - 战斗素材按 48000 Hz 单声道 PCM 16 位准备，不能假设所有原始录音格式相同；
   - 各来源原生采样率不同：RVC（=模型训练率，常见 40k）、Fish（44.1k）、VoxCPM 2（48k）；
   - 不会导致变调（Wwise 把采样率写进 wem 头），但会丢 20k~24k 高频；
   - 用 `tools/normalize_sr.py`，已自动接入打包第 2 步；
   - **顺序不可颠倒**：先对齐采样率，再跑 `boost_loudness.py`（后者直接操作 int16 样本）。

6. **响度基准（`boost_loudness.py`）**：
   - 峰值上限 `--peak-db`（默认 `-6.3`）；压限驱动 `--drive`（默认 `1.3`）；
   - 游戏原版战斗语音 RMS 约 **-21.9 dB**，默认参数下管线输出约 **-17.1 dB**（高 4.8 dB）；
   - 受创四类由 `--match-orig` 按槽位对齐原版发声段响度，其余分类使用通用参数。

7. **打包日志判读**：
   - 容量阶段打印 `已转码 N 条，其中超容量 M 条`；`M=0` 才是通过；
   - **不会再出现** `第 N 轮自适应调整`——该校准器已重写为纯校验器，不再截断任何音频；
   - 超容量时打印完整表格（Hash / 当前大小 / 原版容量 / 超出 / 超出比）并 `exit(1)`，构建中断；
   - 日志是**追加写入**的，多轮构建后需用最后一个 `=== [1/5]` 起算，否则会把旧轮次的告警误判为本次。

8. **逐条试听是唯一可靠判据**：
   - 0.15s 级短音上，`f0`、包络稳定性等统计指标都不可靠；
   - 曾出现「统计指标全部正常但听感完全不可用」；
   - RVC 参数调优（`protect` 0.33→0.5、`index-rate` 调低）对短音改善有限，
     收效甚微时应**换同事件的其他槽位素材**，而不是继续调参。

9. **`Attack_Short` 不是普通攻击语音**：
   - 左键普通攻击主要用于 `ChuZhao_02` / `BiQi_02_Long` / `ShouZhao_*`；
   - 已记录的 `Attack_Short` 引用包括紫冥剑系列、旧钩索和部分处决技；
   - 详见 `docs/03-事件参考/触发频率统计.md`。

10. **参考音色放在 `voice_bank/_refs/`**：
    - 不要放在 `.medias/`（已 gitignore，丢失后代码直接报错）；
    - ⚠️ **`_refs/` 本身也在 `.gitignore` 中，不会进仓库**。刻意设计：音色样本涉声音权且体积大。
      代价是换机器需自行备份，不得依赖 git 恢复。

11. **仓库跟踪范围**：
    - 允许跟踪：代码（Python/C#）、轻量元数据（`work/metadata/` 已跟踪部分）、文档、
      模板母本（`voice_bank/_template/`）、游戏 usmap（`deps/*.usmap`）、
      **打包必需的 Cooked 元数据**；
    - **不得跟踪任何音频**：`voice_bank/*`（除 `_template/`）、`_refs/`、`work/<角色>/`、`release/*`；
    - 保护打包必需的 `packagestore_pure_bulk10.manifest` 和 `scriptobjects.bin`。公开版 `UEProject/ProjectPBZ/` 排除 `Plugins/` 和 `Content/`，Cooked 的 `Metadata/` 仅保留上述两个文件。`WwiseSoundEngine`、`Wwise` 的 UE 插件声明为可选，转码仍然需要完整的 Wwise Authoring。保留必需工程文件，按实际构建验证和[第三方说明](THIRD_PARTY_NOTICES.md)复核。音频禁止进入 Git，包括 Wwise 的 `Originals/`。
    - 提交前运行 `tools/check_release.py` 检查公开文件范围，保留本机私有素材，严禁使用强制添加绕过忽略规则。

12. **提交与推送分离授权**：
    - 修改文件、`git commit`、`git push`、`git reset --hard`、删除资产，**各自独立判断授权**；
    - 用户说"检查""看看"**不等于**授权提交；改完先汇报，等用户明确说"提交"再提交；
    - 严禁未经明确授权执行 `git push`、`git reset --hard`、分支覆盖。

13. **临时文件善后**：
    - 中间产物写到 `<project>/.tmp/`（已 gitignore），不要写系统临时目录；
    - 流水线完成后清理 `.tmp` 内的大目录，严禁垃圾堆积；
    - 若需在 `.tmp/` 建一次性 C# 辅助工具：net10.0 + 引用 `$(PBZ_CUE4PARSE)\CUE4Parse\CUE4Parse.csproj`，
      用完即删，不进仓库。

---

## 🛠️ 五、基础环境自检（Agent 启动前必做）

执行任何生成或打包动作前，先跑这套检查，**不要假设环境就绪**：

```powershell
if (-not (Test-Path -LiteralPath '.\env.ps1')) { throw '先从 env.example.ps1 创建本机配置' }
. .\env.ps1
& $PbzPython -c "import numpy, scipy, soundfile; print('OK')"
& $PbzDotnet --list-sdks
& $PbzFfmpeg -version
& $PbzFfprobe -version
$type = Read-Host '包型 battle、plot 或 plotbattle'
.\tools\check_env.ps1 -Type $type
```

`-CheckTTS` 仅检查内置示例的配置和本机端口。其他工具按自己的接口试生成，端口可达不代表生成质量通过。首次使用若缺数据，按第三节准备后复查。

### 环境变量（`env.ps1` 提供）

| 变量 | 用途 |
|:---|:---|
| `$PbzGameDir` | 游戏安装目录 |
| `$PbzUERoot` | UE 5.7 目录（UnrealPak） |
| `$WwiseRoot` / `$WwiseConsole` | Wwise 2024.1.9 |
| `$PbzCUE4Parse` / `$PbzNatives` | CUE4Parse 源码与编译产物 |
| `$PbzFfmpeg` / `$PbzFfprobe` | ffmpeg 工具 |
| `$PbzDotnet` / `$PbzDotnetHome` | dotnet 路径（.NET 10） |
| `$PbzUsmap` / `$PbzAes` | 解析器必需（usmap + AES 密钥） |
| `$PbzPython` | Python 解释器 |

缺失 WwiseConsole / UnrealPak 时，必须通过 `env.ps1` 核查，**严禁虚构通过结论**。

**构建脚本会主动校验环境**：`build_mod_from_voicebank.py` 与 `build_plot_mod.py` 入口处
调 `require_env()`，三个必需变量（`WWISE_CONSOLE`、`PBZ_UNREALPAK`/`PBZ_UE_ROOT`、`PBZ_PAKS`）
缺失或路径不存在时直接 `exit(1)` 并列出缺哪项。不会回退到本机默认路径。

---

## 📚 六、文档导航（AI 专用：什么任务读哪份）

查阅 `docs/` 时用当前脚本和元数据交叉核实。
不要凭记忆写参数、数字、机制——按任务查下表。

### 6.1 按任务查

| 你的任务 | 必读文档 | 读到什么程度 |
|:---|:---|:---|
| 用户要从零做语音包 | `docs/01-快速开始/用自己的音色制作语音包.md` | 全文，尤其第五节（fill 脚本依赖本地素材池的陷阱） |
| 要跑一次最精简流程 | `docs/01-快速开始/快速开始.md` | 全文（原版资源准备、构建与验收） |
| 构建战斗包 | `docs/04-制作管线/打包与部署.md` 第二、四、五节 | 五步流水线 + 容量校验 + 注入 |
| 构建剧情包 | `docs/03-事件参考/剧情语音.md` 第五、六节 | 生成与打包命令；并注意本档第一节第 2 条的顺序约束 |
| 过场或战后独白仍是原声 | `docs/03-事件参考/剧情语音.md` 第六节 | 排查单句、长轨和回顾混音。新切片须重建预读表。时间错位要核对每句在原轨中的位置 |
| 音频处理（采样率/响度） | `docs/04-制作管线/音频处理管线.md` 第一、二节 | 来源体系 + 完整链路；具体参数见本档第四节 5、6 条 |
| 某个事件是什么、多少条、何时触发 | `docs/03-事件参考/事件总览.md` | 对应分类行即可，不必全文 |
| 哪个事件最常用（决定优化优先级） | `docs/03-事件参考/触发频率统计.md` 第一、二节 | 频率排序表 |
| 要查 EventId / 媒体 Hash / 共享槽位 | `docs/03-事件参考/事件ID与哈希.md` | 按需查；容量计算前必看「共享槽位」 |
| 逐条对照某槽位的原版时长 | `docs/05-数据总表/269条对照总表.md` | 按事件搜索，不要全文读 |
| 报错了 / 现象不明 | `docs/04-制作管线/常见问题与避坑.md` | 按现象查表 |
| 需要理解底层机制 | `docs/02-引擎原理/游戏音频架构.md` | 仅在需要解释原理时读 |

> 大文件（`269条对照总表.md`、`主角全量837条…md`）**禁止全文读取**，
> 用 `rg` 定位后只读目标行。

### 6.2 脚本地图（哪些能调，哪些别碰）

常规流程仅使用下列现行工具。具体参数以当前代码为准。

| 脚本 | 作用 | 参数 |
|:---|:---|:---|
| `check_env.ps1` | 检查本机软件与原版资源 | `-Type` 按目标包型，`-CheckTTS` 可选 |
| `check_assets.py` | 检查素材、原版及旧文件风险 | `--character`、`--type`，剧情加 `--lang` |
| `check_release.py` | 检查公开文件 | 发布前运行 |
| `build_mod_from_voicebank.py` | **主入口**：一键打包 | `--character` `--type` |
| `extract_originals.py` | **从游戏提取原版容器底包**（就地注入必需） | `--battle-only` / `--plot-only` / `--all` |
| `generate_plot_voice.py` | 剧情主清单 TTS 生成 | `--character`、`--lang`、`--backend`。自定义工具加 `--adapter` |
| `normalize_sr.py` | 采样率统一 48kHz | 无（有默认） |
| `boost_loudness.py` | 响度标准化 | 无（有默认） |
| `auto_fit_wems.py` | 容量校验（只检测不修剪） | `--character` |
| `apply_inplace_patch_all.py` | ubulk 就地注入 | `--character` |
| `build_plot_mod.py` | 剧情包封装（被主入口调用） | 位置参数 `jp`/`cn` + `--wem-dir` |
| `build_cutscene_voice.py` | 过场对白轨里魂的台词（按 `cutscene_lines.json` 登记的窗口替换、静音段清零）→ 切片 wem | `--character` `--lang` |
| `build_shared_prefetch.py` | 生成共享库（`VO_CN` / `VO_CN_Seq`）Prefetch 副本表 `shared_prefetch.json`；`--verify` 按游戏读法校验暂存容器。**新登记过场切片后必须重跑** | 无；校验用 `--verify <work 目录>` |
| `build_extra_lines.py` | 重建 / 校验 / 增删补充台词表 `extra_plot_lines.json`（技术字段从游戏重新探测，台词与字幕 key 原样保留） | 无（默认预览）；`--add <事件包> --subtitle-key --zh --ja` / `--remove <事件名>`；`--write` 才写入 |
| `scan_cutscene_lines.py` | 扫描对白轨找魂的台词，登记替换窗口 / 静音段（写 `cutscene_lines.json`） | 子命令 `index` / `scan` / `segment --stem` / `register --stem --start --end`（默认预览，`--write` 才写入） |
| `battle_tasks.py` | 逐 Hash 任务、共享事件、实际发声、进度及可选 TTS 脚本 | `--character`，按需 `--sort usage`、`--hurt-only`、`--min-duration`（秒）、`--event`、`--slot`、`--tts zh` 或 `--tts ja` |
| `battle_vc.py` | 授权音频换声 | `--character`、`--source`，预览 `--dry-run`，实际执行指定 `--adapter` |
| `measure_battle.py` | 从原版战斗容器测量时长，输出 CSV | 无，需已提取战斗容器和 vgmstream |
| `battle_tts_gen.py` | 战斗语气词抽卡 | `--character`、`--expr` 或 `--text` 等。VoxCPM 传 `--ref-audio`，自定义传 `--backend custom --adapter` |
| `battle_tts_select.py` | 抽卡结果筛选 | `--group` `--src` `--out` `--target` |
| `battle_slice_from_plot.py` | 从剧情音频切气流音 | `--character` `--event` `--count` |

**下列历史脚本已归入 [legacy](legacy/README.md)，禁止在新任务中调用**，分两类：

| 类别 | 脚本 | 为什么不能直接用 |
|:---|:---|:---|
| 素材池填充 | `battle_fill_biqi.py` / `battle_fill_hurt.py` / `battle_fill_short.py` / `battle_fit_long.py` | 需传 `--pool` / `--src` 指定自己的素材池（**已无写死路径**，缺参会直接报错）；读 `work/orig_battle/` 作时长参考 |
| 音频后处理 | `battle_compress_gaps.py` / `battle_normalize.py` / `battle_slice_batch.py` / `battle_transient.py` / `battle_trim_silence.py` / `battle_tts_crop.py` / `battle_tts_master.py` / `normalize_tts.py` / `plot_align.py` / `plot_fit.py` / `plot_pick.py` | 特定阶段的专用处理，参数与本机路径绑定 |

这些脚本保留下来是作为**算法参考**（比如 `plot_align.py` 的对齐思路），
不要以它们为依据推断「项目支持某种做法」。需要对应能力时，用现行工具组合实现。
需要新功能时，用上述现行工具组合实现，并向用户说明。

### 6.3 元数据文件职责

数量口径（42/35/269/289/837）见 **第二节第 2 条**，此处不重复。

| 文件 | 作用 | 能否手改 |
|:---|:---|:---|
| `work/metadata/battle_hash_map.json` | **打包器唯一读取**的槽位映射 | 不要改 |
| `work/metadata/events/*.json` | EventId / 媒体 Hash / `MaximumDuration` | 只读 |
| `work/metadata/offsets/*.csv` | 注入用 Hash→Offset/Size | 只读 |
| `work/metadata/cutscene_lines.json` | 过场对白轨里魂的台词、替换窗口、静音段（`build_cutscene_voice.py` 读取） | 不要手改，只用 `scan_cutscene_lines.py register --write` 写入 |
| `work/metadata/cutscene_slices.json` | 过场对白轨切片的位置、原版大小与指纹（`build_plot_mod.py` 校验用） | 同上 |
| `work/metadata/shared_prefetch.json` | `VO_CN` / `VO_CN_Seq` 里被替换媒体的 Prefetch 副本位置、长度与原版指纹（`build_plot_mod.py` 读取，主流和副本一起写）。长度取自游戏元数据（`PbzExtract dump-prefetch`） | 不要手改，只用 `build_shared_prefetch.py` 重建 |
| `work/metadata/extra_plot_lines.json` | 837 条之外魂的单句（事件自带音频，条数以文件为准）：Hash、位置/大小/Prefetch、原版指纹、官方中日字幕（`build_plot_mod.py --extra-wem-dir` 校验用） | 不要手改 |
| `voice_bank/_template/battle_manifest.json` | 战斗分类说明 | 可从 hash_map 重生成 |
| `voice_bank/_template/plot_manifest.json` | 剧情文本母本 | 不可从战斗表重建，个人日文译文用独立文件 |

> `battle_hash_map.json` 的 value 是 **Wwise `PackagedFile.Hash`** 列表，
> 不是 EventId 也不是 MediaId。数量即槽位数。

### 6.4 常用查询命令（不产生改动）

```powershell
. .\env.ps1
& $PbzPython -c "import json;d=json.load(open('work/metadata/battle_hash_map.json',encoding='utf-8'));print(len(d),sum(len(v) for v in d.values()))"
$audio = Read-Host '待检查的 WAV 完整路径'
& $PbzFfprobe -v error -show_entries format=duration:stream=sample_rate,channels -of default=nw=1 $audio
```

### 6.5 任务级通过判据

**战斗包需满足以下三项**
1. 日志末段有 `>>> 恭喜！[<角色>] 战斗 Mod 编译完成！<<<`；
2. 日志末段有 `已转码 269 条，其中超容量 0 条`，并且 9 个容器累计注入 269 条。
3. `Get-ChildItem release/<角色>_battle/` 有且仅有同名三件套（`.pak`/`.ucas`/`.utoc`）。

**构建剧情包额外的判据**：
- 按 `work/metadata/master_manifest_837.json` 核对 837 个事件对应的 WAV，主目录可能有额外文件，另查 `cutscene/` 和 `extra/`。
- 分别核对纯剧情与合一包中实际替换的媒体，前者保留原版战斗语音，后者需匹配本角色的战斗 WEM。

**构建前必须先核对素材数量及旧文件。** 使用 `check_assets.py`，按本轮目标核对每类数量、已有 WEM 和原版参考。剧情与合一包分别对相应暂存目录执行共享预读校验，并检查最终封装容器。体积只供参考，不可作为内容完整的证据。

---

## ✅ 七、交付与汇报格式

### 7.1 交付前自检清单

在向用户宣告"完成"之前，逐条打勾：

- [ ] 我说到的每个脚本参数，都在源码里 `rg add_argument` 确认过？
- [ ] 我提到的每个路径，都 `Get-ChildItem` 或 `Test-Path` 确认存在？
- [ ] 我引用的每个数字，都是从 json/csv/ffprobe 实测取的，不是记忆？
- [ ] 我是否实际运行过（而非仅改完代码）？若没跑过，是否明确标注"未验证"？
- [ ] 打包日志里容量阶段是否为 `其中超容量 0 条`？
- [ ] 产物是否 `Get-ChildItem release/` 确认三件套齐全、命名符合规范？
- [ ] 是否区分了"代码已写 / 单测通过 / 真实运行验证"三种状态？
- [ ] 改动前是否备份了 `voice_bank` 下的音频？
- [ ] 是否遵守了提交与推送的分离授权（没有擅自 commit/push）？

**未通过上述检查却宣告完成，视为任务失败。**

### 7.2 汇报格式（四项必备）

1. **改动文件**（路径列表）；
2. **改了什么**（按文件说明）；
3. **验证结果**：区分「已运行」与「已验证」，并列出未验证项；
4. **残留风险 / 阻塞项**。

示例：

```
改动文件：tools/auto_fit_wems.py
改了什么：达标日志中的硬编码 269 改为实际检查数
验证结果：已运行 —— rg 确认无硬编码残留；未验证 —— 未实际跑一次打包
残留风险：无
```

> 不得用「编译通过」代替「跑通了」，不得用「接口可达」代替「功能正确」。
