# 第三方资源与使用说明

本项目是《影之刃零》的非官方社区语音 Mod 制作工具。游戏、台词、音频及其他相关内容的知识产权归各自权利人所有。项目原创代码尚未指定开源许可证。

## 随源码提供的资源

制作语音包需要安装正版游戏。下列文件用于读取本机游戏资源、准备替换音频和封装 Mod。

| 仓库内容 | 用途 |
|---|---|
| `deps/aes.txt` 和 `deps/*.usmap` | 为资源提取工具提供游戏资源读取所需的密钥和结构映射。 |
| `docs/05-数据总表/`、`voice_bank/_template/` 和 `work/metadata/` | 提供中日文台词及字幕对照、事件映射、媒体位置、容量和预读信息，供录制、替换和校验使用。 |
| `WwiseProject/` 和 `UEProject/` 中的工程配置、Cooked 清单及 `scriptobjects.bin` | 供 WwiseConsole 转码和 UnrealPak 封装使用。使用者需另行安装对应软件。 |

## 本地素材与成品分享

游戏本体、原版音频及容器、角色录音、参考音色、模型权重和成品 Mod 均不随源码提供。原版资源从本机游戏中提取。即使只替换部分语音，生成的容器也可能包含未替换的原声。

使用或分享这些内容时，请查阅适用的[游戏最终用户许可协议](https://store.steampowered.com/eula/4115450_eula_0?l=english)及权利人另行授予的许可，并确认其覆盖计划中的用途和分发方式。游戏相关许可不会自动授予第三方录音、模型、软件或工程预设的使用权。

## 本地工具与依赖

下列工具由使用者按照各自的许可安装或获取。公开源码时请勿附带本机安装目录、编译缓存、原生库或模型权重。若需另外分发工具，请以实际版本的许可证和随附声明为准。

| 组件 | 用途和许可依据 |
|---|---|
| Audiokinetic Wwise | 使用本机 WwiseConsole 转码。Wwise Unreal 集成源码 `Wwise/Public/Wwise/Stats/Wwise.h` 文件头（© 2025 Audiokinetic Inc.）要求有效许可，使用受所附用户协议或书面协议约束。集成源码已排除，Authoring 工程和工厂预设的分发权限还需按安装版本和实际签署的协议核实。 |
| Epic Games Unreal Engine | 本地编译清单生成工具并运行 UnrealPak。[Unreal Engine EULA](https://www.unrealengine.com/eula/unreal)第 4、5 条分别规定产品和引擎技术的分发，对引擎工具的公开分发渠道另有限制。请勿将本机 UnrealPak、引擎程序集或插件源码打包上传。 |
| CUE4Parse | `PbzExtract` 通过本地源码引用解析库。[对应提交的 LICENSE](https://github.com/FabianFG/CUE4Parse/blob/85495b5e126203d68ae3bf84e37fe31abd56a0e5/LICENSE)采用 Apache-2.0，分发时留意第 4 节关于许可证副本、变更标记和声明的要求。 |
| Oodle、zlib-ng | CUE4Parse 可能在缺少原生库时联网下载。[OodleUE 的 EULA 提示](https://github.com/WorkingRobot/OodleUE/blob/main/README.md#eula-notice)指向 Unreal Engine EULA。[Zlib-ng.NET](https://github.com/NotOfficer/Zlib-ng.NET/blob/master/LICENSE) 采用 MIT，其底层 [zlib-ng](https://github.com/zlib-ng/zlib-ng/blob/develop/LICENSE.md) 有单独的许可。 |
| vgmstream、FFmpeg | vgmstream 负责 WEM 解码，其 [COPYING](https://github.com/vgmstream/vgmstream/blob/master/COPYING) 要求复制时保留版权及许可声明。随发行包提供的 DLL 需逐项核对。[FFmpeg 许可说明](https://ffmpeg.org/legal.html)指出默认适用 LGPL 2.1 或更新版本，启用 GPL 组件会改变许可条件。 |

## 声音、模型和云服务

- 只使用有权录制、克隆和转换的声音。发布前分别确认原始录音、说话人授权、模型权重及合成结果的使用范围。请勿把私人录音、模型、凭据或含有授权信息的日志发到公开 Issue。
- [VoxCPM](https://github.com/OpenBMB/VoxCPM/blob/main/LICENSE) 的代码采用 Apache-2.0。[RVC 参考实现](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/blob/main/LICENSE)和 [whisper.cpp](https://github.com/ggml-org/whisper.cpp/blob/master/LICENSE) 的代码采用 MIT。使用其他分支、模型或声音索引时，请核对实际来源附带的条款。代码许可不自动覆盖模型和声音内容。
- 在 [Fish Audio 创建音色](https://fish.audio/app/professional-voice-clone/create-voice/)前请核实对样本的使用权限。调用云端合成会向服务商发送台词和参考音色标识，可能产生费用。调用前核实台词能否交给第三方处理，并查看所用账户的[套餐与使用条件](https://fish.audio/plan/)。
