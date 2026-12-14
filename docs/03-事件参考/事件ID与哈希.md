# 事件 ID 与哈希

三类标识符，用途完全不同，**不要混淆**。

| 标识 | 算法/来源 | 用途 |
|:---|:---|:---|
| **EventId** | `FNV-1(事件名转小写)` | Wwise 事件 ID，可用算法离线算出 |
| **MediaId** | 游戏内分配 | 媒体条目 ID，不用于打包 |
| **PackagedFile.Hash** | 游戏内生成，算法未知 | **`battle_hash_map.json` 的值，打包唯一依据** |

> ⚠️ 打包用的是 **`PackagedFile.Hash`**，不是 EventId，也不是 MediaId。
> 早期文档曾混淆这三者，导致槽位对不上。

---

## 关键换算

**EventId = FNV-1(事件名转小写)**，42 个事件全部验证通过（CUE4Parse `WwiseFnv.GetHash`）：

```python
def fnv1(s):
    h = 2166136261
    for b in s.lower().encode():
        h = ((h * 16777619) & 0xFFFFFFFF) ^ b
    return h

fnv1('SFX_Combat_VO_Hun_Break')  # => 3983252889  ✅ 与游戏内一致
```

这意味着**即使不做解包，也能离线算出任意事件的 EventId**。

---

## 42 个事件（按中文媒体数降序）

| 事件名 | EventId | 中文媒体 | 英文媒体 |
|---|---:|---:|---:|
| SFX_Combat_VO_Hun_BiQi_01_DuanCu | 2022933092 | 68 | 68 |
| SFX_Combat_VO_Hun_Hurt | 1548921999 | 16 | 16 |
| SFX_Combat_VO_Hun_Hurt_Heavy_Mix | 3561579136 | 15 | 15 |
| SFX_Combat_Vo_Hun_Break | 3983252889 | 11 | 11 |
| SFX_Combat_Vo_Hun_Charge_Release_Heavy | 2768159370 | 11 | 11 |
| SFX_Combat_VO_Hun_ChuZhao_01_DuanCu | 4266354877 | 10 | 10 |
| SFX_Combat_VO_Hun_XiQi_01 | 1867924855 | 10 | 10 |
| SFX_Combat_Vo_Hun_Attack_Short | 47572535 | 9 | 9 |
| SFX_Combat_Vo_Hun_Charge_Short | 3361355479 | 9 | 9 |
| SFX_Combat_VO_Hun_ShouZhao_LongBlade | 292876386 | 9 | 9 |
| SFX_Combat_VO_Hun_BiQi_02_Long | 3170668515 | 8 | 8 |
| SFX_Combat_Vo_Hun_Charge_Release_Light | 4184934191 | 8 | 8 |
| SFX_Combat_Vo_Hun_Cough | 1896913378 | 8 | 8 |
| SFX_Combat_VO_Hun_ZhongZhuan | 355904034 | 8 | 8 |
| SFX_Combat_VO_Hun_ChuZhao_02 | 713812877 | 7 | 7 |
| SFX_Combat_VO_Hun_Hurt_BiXian | 3928673361 | 7 | 7 |
| SFX_Combat_Vo_Hun_Execute_Attack_Heavy | 4272456752 | 6 | 6 |
| SFX_Combat_VO_Hun_ShouZhao_DoubleBlade | 3030376889 | 6 | 6 |
| SFX_Combat_Vo_Hun_Snort | 3266440180 | 5 | 5 |
| SFX_Combat_VO_Hun_Burp_Short | 2004374558 | 4 | 4 |
| SFX_Combat_Vo_Hun_Charge_Long | 2795195553 | 4 | 4 |
| SFX_Combat_Vo_Hun_Hurt_Heavy | 2158740095 | 4 | 4 |
| SFX_Combat_VO_Hun_ShouZhao_TangBlade | 2854507056 | 4 | 4 |
| SFX_Combat_VO_Hun_Burp | 2795906221 | 3 | 3 |
| SFX_Combat_VO_Hun_Burp_BiXian | 1694778271 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_Fly | 3324216673 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_Fly_Light | 4084281272 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_Long | 3029589772 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_Pre | 3829810929 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_Pre_Light | 4116614408 | 3 | 3 |
| SFX_Combat_VO_Hun_JinGu_QiShen | 984185684 | 3 | 3 |
| SFX_Combat_Vo_Hun_Stand | 2666601044 | 3 | 3 |
| SFX_Combat_Vo_Hun_Charge_Heavy_Short | 1680754719 | 3 | 3 |
| SFX_Combat_Vo_Hun_Heavy_Release | 2928941235 | 3 | 3 |
| SFX_Combat_VO_Hun_Charge_SuperLong | 3422947254 | 2 | 0 |
| SFX_Combat_Vo_Hun_Charge_Heavy_Long | 3843837961 | 2 | 2 |
| SFX_Combat_Vo_Hun_Special_Stifle | 1951486461 | 2 | 2 |
| SFX_Combat_Vo_Hun_Weapon_Break | 2842185792 | 2 | 2 |
| SFX_Combat_VO_Hun_ZhongZhuan_01 | 3914557184 | 1 | 1 |
| SFX_Combat_VO_Hun_HuXi_Fast | 3964629805 | 0（纯 SFX，无语言） | — |
| SFX_Combat_VO_Hun_HuXi_Slow | 4261733376 | 0（纯 SFX，无语言） | — |
| SFX_Combat_VO_Hun_JinGu_Long_Stop | 3263924923 | 0（纯 SFX，无语言） | — |

---

## 媒体哈希与共享槽位

`battle_hash_map.json` 定义 **35 个分类 / 269 个哈希槽位**。

### 哈希唯一性校验

269 个槽位对应 **269 个唯一哈希**，跨分类无冲突：

```python
import json
hm = json.load(open('work/metadata/battle_hash_map.json', encoding='utf-8'))
seen = {}
conflict = []
for ev, hs in hm.items():
    for h in hs:
        if h in seen:
            conflict.append((h, seen[h], ev))
        else:
            seen[h] = ev
print(f'槽位总数: {sum(len(v) for v in hm.values())}')
print(f'唯一哈希: {len(seen)}')
print(f'跨分类冲突: {len(conflict)}')
# 期望：269 / 269 / 0
```

### 4 个游离事件实际是共享槽位

经比对 `EventCookedData` 的 `PackagedFile.Hash`：

| 游离事件 | 哈希 | 共享给 |
|:---|:---|:---|
| `Burp_BiXian` | 2450068906 / 4045009520 / 775088344 | `Burp`（完全相同） |
| `JinGu_Fly` | 1728422263 / 1381253305 / 1079780839 | `JinGu_Fly_Light` |
| `JinGu_Pre` | 243712367 / 1226552276 / 3552004696 | `JinGu_Pre_Light` |
| `ZhongZhuan_01` | 1749514649 | `ZhongZhuan` 第 7 个中文媒体，打包槽位 0 |

**结论**：这 4 个事件的音频**已通过共享分类被打包**，无需额外处理。

### MaximumDuration 上限

每个事件 JSON 含 `MaximumDuration` 字段（秒）。制作时用它评估句尾被截断的风险，实际播放行为需要进游戏验证。

各事件差异极大：

| 事件 | MaximumDuration |
|:---|:---:|
| `Attack_Short` | **0.188s** |
| `ShouZhao_LongBlade` | **0.30s** |
| `BiQi_01_DuanCu` | **0.455s** |
| `Charge_Short` | **0.53s** |
| `Stand` | **3.12s** |
| `Weapon_Break` | **3.89s** |

查询方法：

```python
import json
d = json.load(open('work/metadata/events/<事件名>.json', encoding='utf-8'))[0]
print(d['MaximumDuration'])
```

> `check_assets.py` 对超过最短事件参考时长 1 毫秒以上的战斗 WAV 发出提醒。容量按转码后的 WEM 字节数单独校验，超容量会停止打包。

### 共享 Hash 必须按最严上限压

一条底层音频（Hash）可能被多个事件引用，**按宽松上限配会破坏另一个事件**。

长刀与唐刀收招共用下列媒体，表中按原版中文 `Media` 数组的先后顺序计数。

| Hash | 引用 A | 引用 B |
|:---|:---|:---|
| `2378200777` | `ShouZhao_LongBlade` 第 6 个媒体，上限 0.30 秒 | `ShouZhao_TangBlade` 第 2 个媒体，上限 2.43 秒 |

打包时只填 `ShouZhao_TangBlade` 的槽位 1（`001.wav`）。按唐刀上限选一条 0.45 秒的录音会超过长刀上限。选材还要核对这个槽位的原版总长和容量，详见[原版事件与打包槽位](事件总览.md#原版事件与打包槽位)。

---

## 剧情语音的中英双套槽位（重要）

> 适用范围：剧情 837 条（`Vo_Plot_*`），与上面 42 个战斗事件无关。

### 结论：中英是两套完全独立的 Hash，不是共用

同一条剧情台词，中文和英文各自有 **独立的 MediaId 和 PackagedFile.Hash**。
实测 790 条双语台词：

| 项 | 中文 | 英文 |
|:---|:---|:---|
| 唯一 Hash 数 | 774 | 774 |
| **Hash 交集** | **0（完全不重叠）** | |
| MediaId 相同条数 | **0 / 744** | |

**不要假设中英共用槽位，也不要试图从中文 Hash 推算英文 Hash**——两者无任何换算关系，
必须各自实测取得。

### 837 条的媒体存放位置分两类

| 类型 | 条数 | 媒体所在容器 | 探测方式 |
|:---|:---:|:---|:---|
| `loc == event` | **774** | 该事件包自带的 `.ubulk` | 有独立事件包，可直接解 |
| `loc == VO_CN` / `VO_CN_Seq` | **63** | 共享库 `VO_CN.ubulk` / `VO_CN_Seq.ubulk` | 有 `.uasset` 但无自带 `.ubulk` |

英文侧的对应容器：`VO_EN.ubulk`（992 MB）/ `VO_EN_Seq.ubulk`（183 MB），
与 `VO_CN` 是**两个互不相干的文件**。

### 英文配音覆盖率

| 结果 | 条数 |
|:---|:---:|
| 拿到英文 Hash（双语齐全） | **790 / 837** |
| 官方无英文配音 | **47** |

无英文的 47 条集中在：终章连续镜头（`End_Seq149/153/154/156/158/159`、
`End_DC1C2B_LengTu1_Hun_1`）、序章观刀（`Prologue_04_GuanDao_Hun_17/17_1/20`）、
`XiMeng_Seq123_*`、以及若干 `_ZiYan` 旁白。

### ⚠️ 英文槽位普遍比中文窄

**这是想用日文/中文音频去覆盖英文时最大的障碍。**

实测 744 条 event 类英文原版 wem：

| 对照 | 条数 |
|:---|:---:|
| 英文原版时长 **短于** 中文原版 | **335 / 744** |
| 英文 wem 字节数小于中文 | 275 / 744 |

极端样例（英文只说了很短一句，中文/日文是完整念完）：

| 事件 | 中文原版 | 英文原版 | 差值 |
|:---|:---:|:---:|:---:|
| `Vo_Plot_XMJX_XMJX1a_Hun_3` | 10.29s | **1.92s** | −8.37s |
| `Vo_Plot_FXSD_ShanShenMiao_Hun_1_ZiYan` | 10.11s | **2.02s** | −8.01s |
| `Vo_Plot_YBZL_GJXZ5_Hun_2` | 9.28s | **2.68s** | −6.59s |
| `Vo_Plot_XiMeng_DaMo_Hun_2` | 4.02s | **0.82s** | −3.20s |

超出量分布（日文时长 − 英文时长）：

| 超出 | 条数 |
|:---:|:---:|
| ≤0.3s | 77 |
| ≤0.5s | 114 |
| ≤1.0s | 208 |
| **>1.0s** | **127** |

> `build_plot_mod.py` 的 `load_inputs()` 有硬校验：`len(new) > x['size']` 直接
> `raise ValueError`，构建中断。所以**改装不下的音频无法靠“先塞进去”绕过**，
> 必须在素材阶段就压到英文槽位容量以内。

### 顺带实测到的两个坑

1. **`VO_CN` 与 `VO_CN_Seq` 前缀歧义**
   `dump-bulkmap` 原用 `StartsWith` 匹配包路径，`VO_CN` 会被 `VO_CN_Seq` 抢走。
   已修为优先精确匹配（`Program.cs` 的 `DumpBulkMap`）。

2. **共享库英文条目可能为静音占位**
   样例 `Vo_Plot_End_Seq152_Hun_p1` 的英文 wem 仅 1303 字节，解码后
   `max_volume: -91.0 dB`（纯静音），但**时长仍是完整 6.262s**。
   所以**不能靠“字节数 / 48000 / 2”反推可用时长**，必须用 `vgmstream-cli.exe`
   解码后 `ffprobe` 实测。

### 探测命令

`tools/PbzExtract` 已内置以下只读命令（不修改任何资产）：

在项目根目录载入配置，输出写入单独的临时目录。批量清单每行一个完整事件包路径，不含扩展名。

```powershell
. .\env.ps1
$extract = '.\tools\PbzExtract\bin\Release\net10.0\PbzExtract.exe'
$dest = Join-Path $PWD ('.tmp/lang-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dest | Out-Null
& $extract dump-media 'ProjectPBZ/Content/Wwise/VO_EN' --out "$dest/vo_en.csv"
$eventPath = Read-Host '一个事件包路径'
& $extract dump-lang-media $eventPath --out "$dest/one.tsv"
$list = Join-Path $dest 'events.txt'
$eventPath | Set-Content -LiteralPath $list -Encoding UTF8
& $extract batch-lang-media --list $list --out "$dest/langmap.tsv"
& $extract batch-events --list $list --out $dest --filter 'English(US)'
Get-Content -LiteralPath "$dest/missing_events.txt"
```

> ⚠️ **必须走 batch 入口。** 顶层 `event` / `dump-lang-media` 每次调用都要重新
> 挂载全部游戏 Paks（约 145 GB），单次 1~2 秒；774 个事件串行就是 20+ 分钟。
> `batch-*` 只挂载一次，同样的量 1~2 分钟跑完。

---

## 元数据结构

事件元数据在 `work/metadata/events/<事件名>.json`：

```
EventCookedData.EventLanguageMap[]          按语言分组
  .Key.LanguageName                          Chinese / English(US)
  .Value.EventId                             FNV-1 算出的事件 ID
  .Value.Media[]                             
    .MediaId                                 媒体 ID
    .PackagedFile.Hash                       ★ 打包用的哈希
    .DebugName                               原始素材文件名（可追溯来源）
```

---

## Wwise 授权限制

请根据自己的项目类型及用途核实当前版本 [Wwise 许可条件](../../THIRD_PARTY_NOTICES.md)，勿按战斗槽位数推算授权范围。
