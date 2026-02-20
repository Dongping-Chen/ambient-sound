# Chill with You 环境声解包与编排分析

## 1) 解包结果
- 音频主包：`Chill With You_Data/StreamingAssets/aa/StandaloneWindows64/audio_assets_all_f4864cc9d3a4fa612bab728da6632a0b.bundle`
- 目录源：`Chill With You_Data/StreamingAssets/aa/catalog.json`
- 解包脚本：`tools/extract_ambience.py`
- 复现命令：`python tools/extract_ambience.py`
- 已导出环境声子目录：`analysis/ambient/unpacked_ambience`
  - `analysis/ambient/unpacked_ambience/fsb`：64 个 ambience 音频（FMOD FSB5）
  - `analysis/ambient/unpacked_ambience/ambience_manifest.csv`：每条环境声的名称/偏移/长度/采样参数
  - `analysis/ambient/unpacked_ambience/all_audio_entries_in_bundle.csv`：该 bundle 内全部 118 条音频
  - `analysis/ambient/unpacked_ambience/extract_summary.json`：本次提取统计

## 2) 素材清单（Ambience）

### AmbientBGM（27）
- BirdChorus (41.17s)
- Chicada (27.52s)
- City (40.99s)
- CookSimmer (18.48s)
- CookTypeB (19.84s)
- Crickets (83.83s)
- Fireplace (33.08s)
- Flog1 (31.62s)
- Flog2 (20.00s)
- GameDemoLock (6.11s)
- HeavyRain (24.58s)
- Higurashi (31.20s)
- Jellyfish (29.44s)
- LightRain (32.00s)
- Onsen (48.34s)
- PinkNoise (6.11s)
- RadioNoise (19.52s)
- Rainthunder (42.72s)
- RecordNoise (12.41s)
- RoomNoise (11.42s)
- Sea (46.27s)
- Train (48.25s)
- TurtleDove (10.62s)
- Underwater (30.63s)
- Whale (60.90s)
- Wind (29.87s)
- WindBell (17.92s)

### AmbientSE（37）
- Bubul_SE_LittleMovement (0.43s)
- BulBul_SE_BookPut_v1 (0.25s)
- Bulbul_SE_ChairCaster (0.70s)
- Bulbul_SE_CoffeeMaker_All (13.95s)
- bulbul_se_fireworks_parapara_0221 (1.33s)
- bulbul_se_fireworks_short_0219 (2.23s)
- Bulbul_SE_HandClap_v1 (0.19s)
- Bulbul_SE_keyboardMove_v1 (0.41s)
- Bulbul_SE_MechanicalKeyboard_01 (9.37s)
- Bulbul_SE_MechanicalKeyboard_02 (8.48s)
- Bulbul_SE_MechanicalKeyboard_03 (10.35s)
- Bulbul_SE_PantographKeyboard_01 (8.62s)
- Bulbul_SE_PantographKeyboard_02 (7.22s)
- Bulbul_SE_PantographKeyboard_03 (10.64s)
- Bulbul_SE_WindowClose (2.13s)
- Bulbul_SE_WindowOpen (5.29s)
- ChairCreaking (0.97s)
- DropPen (1.74s)
- FridgeDoorClose (1.00s)
- FridgeDoorOpen (0.60s)
- KeyboardTyping (34.33s)
- KitchenWashingCup_1 (9.47s)
- KitchenWaterOnly_1 (9.47s)
- MoveKeyboard (0.67s)
- MoveNote (0.97s)
- PageFlipSound_Novel (0.57s)
- PageFlipSound_Textbook (0.71s)
- PlaceCup (0.37s)
- PlaceCupOnSaucer (0.31s)
- RubbingClothes_1 (3.99s)
- RubbingClothes_2 (1.62s)
- RubbingClothes_3 (1.30s)
- SitSofa (1.92s)
- StickPenIntoNote (0.62s)
- TakeOutFromFridge_1 (2.42s)
- Walk (3.48s)
- WritePen (7.13s)

## 3) 它的“舒服感”是怎么做出来的（编排逻辑）

下面是从 IL 反编译直接看到的关键链路。

### 3.1 分总线管理，不把一切塞到一个总音量里
- `AudioMixerType` 分成 `Master/Music/SystemSE/Voice/AmbientBGM/AmbientSE`
- 见：`analysis/ambient/il_mixer_manualupdateall.txt`、`analysis/ambient/il_mixer_manualupdatevolume.txt`
- 结果：环境底噪（AmbientBGM）和环境事件声（AmbientSE）可以独立控制，不会互相“抢增益”。

### 3.2 最终音量是多层乘法，再转 dB 进 Mixer
- 见：`analysis/ambient/il_mixer_getdecibel.txt`
- 每个 Bus 的核心是：
  - 用户设置音量（SettingData）
  - × 主数据系数（`AllVolumeMaster.GetVolume`）
  - × 场景淡入淡出系数（`_scenarioFadeVolume`，用于 Music/Voice/AmbientBGM/AmbientSE）
  - 最后 `VolumeToDecibel()` 写入 AudioMixer 参数
- 这个结构的好处：可以同时做到“玩家可调 + 设计师基准 + 剧情过场压混”。

### 3.3 场景切换时统一淡变，不突兀
- 见：`analysis/ambient/il_mixer_fadeforscenario.txt` 与对应 lambda 文件
- `FadeVolumeForScenario(to, duration)` 用 DOTween 改 `_scenarioFadeVolume`，并在每次更新时 `ManualUpdateAllVolume()`
- 这会把 ambience 与音乐/语音同步做平滑衰减或恢复，避免硬切。

### 3.4 AmbientBGM 与 AmbientSE 分工明确
- AmbientBGM 播放路径：`RoomAmbientSoundService.Play/Replay`
  - 见：`analysis/ambient/il_roomambient_play.txt`、`analysis/ambient/il_roomambient_replay.txt`
  - 参数特征：`Volume` clamp 到 [0,1]，`Pitch<=0` 时强制 1，支持 loop、允许/禁止重复实例
- AmbientSE 播放路径：`AmbientSeService.Play`
  - 见：`analysis/ambient/il_ambientse_play.txt`
  - 参数特征：`VolumeRate` clamp 到 [0,1]，固定 pitch=1，默认非循环，支持是否允许重复

### 3.5 用“名字索引播放器”做精准控制
- 见：`analysis/ambient/il_roomambient_changevolume.txt`、`analysis/ambient/il_roomambient_stop.txt`、`analysis/ambient/il_roomambient_currentvolume.txt`
- 通过 `GetAudioPlayerByName/GetAudioPlayersByName` 对某个 ambience clip 精确改音量/停止/查询，便于微调层次。

## 4) 从素材分布看它的编排策略
- AmbientBGM：27 条，平均约 30.55s（最长 83.83s）  
  - 作用：持续“底床”（风、雨、城市、海、水下、虫鸣等）
- AmbientSE：37 条，平均约 4.47s（大量 < 2s）  
  - 作用：稀疏前景事件（翻页、落笔、椅子、杯子、开窗、走路等）

这是一种典型“稳态底床 + 低频事件点缀”的舒适配方。底床负责连续性，短 SE 提供生活感和注意力微刺激，但不持续占带宽。

## 5) 复刻时可直接借鉴的做法
- 拆两层：`AmbientBed`（循环）+ `AmbientFoley`（短事件）
- 给两层独立 Bus，并保留一个统一 `ScenarioFade` 乘子做剧情/状态过渡
- 所有运行时入参先 Clamp，再进 Mixer（防止异常参数导致刺耳峰值）
- 控制重复实例（例如键盘/翻页可允许，某些大声事件建议禁止叠加）
- 让事件声“短、轻、稀疏”，把舒适感主要交给稳定底床

## 6) 备注
- 本次已用 `vgmstream-cli` 批量转出 wav：`analysis/ambient/unpacked_ambience/wav`（64 个文件，全部成功）。
- `ffmpeg` 对该批 FSB5 仍会报“未实现”；脚本已改为优先 `vgmstream`，失败时再回退 `ffmpeg`。
