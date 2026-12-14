# 音色素材目录规范

`voice_bank/` 中只有 `_template/` 的清单和说明随仓库分发。`_refs/` 和角色音频都由你本地准备，Git 无法帮你找回。替换音频前另存备份，保留角色、语言、完整分类名与文件名。

```text
voice_bank/
├── _template/                    清单母本
├── _refs/                        可选的授权参考音频和对应台词
└── <角色标识>/
    ├── battle/<事件名>/000.wav   战斗按分类、文件名排序
    └── plot/<语言>/              zh 或 ja
        ├── <事件名>.wav          主剧情
        ├── extra/<事件名>.wav    可选补充单句
        └── cutscene/<key>.wav    可选过场台词
```

## 战斗

- [发声模板](battle_prompts.csv)给出各分类的表演建议和中日语气词。[逐 Hash 时长](battle_timing.csv)记录原始采样率、总样本数与估计发声样本数。用[战斗清单工具](../../docs/01-快速开始/战斗语音制作.md)按角色汇总缺项、时长、容量和归档路径。
- [战斗分类表](battle_manifest.csv)便于查阅。打包时以 [battle_hash_map.json](../../work/metadata/battle_hash_map.json) 中的分类名、哈希顺序和数量为准。当前 35 个分类、269 个槽位。
- 每类的 WAV 数量与该类槽位数相等。使用 `000.wav`、`001.wav` 等等宽编号，按文件名排序对应槽位。不要用重复文件填补缺口。
- 使用 48 kHz 单声道 PCM 16 位 WAV。对齐[原版发声长度](../../docs/05-数据总表/269条对照总表.md)，补静音用绝对零。超过容量时构建会中断，不会截断音频。

## 剧情

- [plot_manifest.json](plot_manifest.json) 提供 `event_name`、`target_duration_sec`、`zh_text`、`ja_text` 和类型，也可用[表格](plot_manifest.csv)查阅。
- 每种语言单独准备 837 个主事件，按 `event_name` 原样命名。空台词、缺日文字幕和带对白长轨要单独核对，见[剧情语音第五、六节](../../docs/03-事件参考/剧情语音.md)。
- 补充单句按 [extra_plot_lines.json](../../work/metadata/extra_plot_lines.json) 的 `name` 命名，规格跟原媒体一致。过场素材按 `build_cutscene_voice.py` 导出的 `_lines.csv` 准备，生成切片后重新打包。

素材可以录制或合成。剧情和战斗都可以[接入其他 TTS](../../docs/01-快速开始/用自己的音色制作语音包.md#接入自己的语音工具)。内置 VoxCPM 示例需要 `--ref-audio`，自定义工具按实际需要传入参考信息。准备完按[制作指南](../../docs/01-快速开始/用自己的音色制作语音包.md)检查、打包，安装只选[一个版本](../../release/README.md)。
