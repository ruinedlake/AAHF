# Arknights AI Copilot

Windows 桌面工具，可按干员练度筛选《明日方舟》单关作业，查看缺员、助战和练度差距。可选用 MAA 执行作业，或通过 DeepSeek 生成待验证的作业草稿。

[配置文档](配置文档.md) · [下载清单](docs/下载清单.md) · [第三方组件与许可证](第三方组件说明.md)

**参考项目**　梳理单关作业搜索、干员练度比对和助战推荐流程时，我们参考了 [OriginiumLab/MAA-PRTS](https://github.com/OriginiumLab/MAA-PRTS) 的设计。感谢该项目的维护者和贡献者。

## 环境准备

1. 安装 **64 位 Python 3.11+**（安装时勾选 Add python.exe to PATH）。
2. 双击项目根目录的 **`一键配置.cmd`**，创建 `.venv` 并安装依赖。也可以手动运行以下命令。

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1
   ```

3. 双击 [launch-gui.cmd](launch-gui.cmd) 打开窗口。可先用 `samples/` 中的示例离线测试。
4. 如需截图识别或执行作业，请按[下载清单](docs/下载清单.md)单独安装 MAA 和模拟器，再到「设置」页配置连接。

所有外部组件的版本、官方下载地址和完整性检查都整理在 **[docs/下载清单.md](docs/下载清单.md)**。

## 启动

源码版使用 `launch-gui.cmd` 启动，优先使用项目虚拟环境。需要无控制台窗口的启动器时，可选编译 `ArknightsCopilot.exe`。

点击左侧的**干员 / 找作业 / AI 生成 / 设置**，或用 `Ctrl+1`～`Ctrl+4` 切换页面。窗口会记住上次的大小。表格行高至少 44 像素，随系统字体缩放调整。

[启动器源码](scripts/launcher.c)可以通过以下脚本编译。

```powershell
scripts\build-launcher.cmd
```

找不到 gcc 时会提示把 MinGW 加进 PATH。没有 Python 的话，双击 `launch-gui.cmd` 可以看到具体报错。

### 首次使用 / 换机器

**最省事的方式：打开程序，点右上角「配置向导」→「自动检测」→「测试连接」→「保存」。** 它会自动找 MAA、模拟器 adb 和端口，并把结果写进 `config/maa.local.json`。

也可以手动指定，三选一：

- 设置环境变量 `MAA_DIR` 指向 MAA 安装目录；
- 新建 `config/maa.local.json`：`{"maa_dir": "D:\\你的 MAA 目录", "adb": "...", "address": "127.0.0.1:16384", "connection": "MuMuEmulator12"}`；
- 或运行时传 `--maa-dir` / `--adb` / `--address` / `--connection`。

MAA 的 ADB 路径、模拟器地址来自该 MAA 目录下的 `config/gui.new.json`（MAA 自己保存的连接设置）。GUI 连不上时会提示缺 ADB 路径。

## 使用后会留下什么 / 怎么清理

个人配置写在 `config/maa.local.json`。请只提交 [配置模板](config/maa.example.json)，不要把实际账号、Token 或 API Key 写进示例、截图或问题报告。

| 位置 | 内容 |
|---|---|
| `.runtime/OperBoxData*.json` | 你的干员 box（账号练度） |
| `.runtime/maa/debug/` | MAA 日志、游戏截图（含设备、ADB、画面） |
| `.runtime/maa-runs/` | 执行报告、结算截图 |
| `.runtime/auto/` | 下载的作业 |
| `.runtime/prts-likes/` | 按作业 ID 保存的点赞去重记录。清除运行数据后本机不再保留这些记录 |
| `tools/MAA/config/`、`debug/`、`cache/`、`data/*.json` | MAA 自己写的连接设置、日志、缓存 |

用完双击 **`scripts\clean-traces.cmd`** 一键清掉（只清这个文件夹里的，不会动你另装的 MAA）。

注意它也会删 `tools/MAA/config/`——如果你把 `tools/MAA` 当作主 MAA 用，连接设置需要重新配。系统层面的「最近使用」「Prefetch」不在脚本范围内。

## 现在能做什么（v0.6）

- 解析 / 校验 prts.plus 风格的 Copilot JSON（含中文动作名、方向别名、未知字段原样保留）；
- 在桌面窗口用森空岛扫码或一图流只读 Token，同步干员等级、精英化、潜能、技能专精和模组。
- 保存干员练度 JSON，也支持通过 MaaCore 截图采集基础练度；
- 按关卡和 BOX 查找、排序作业。三个页签都支持手动尝试。
- 可选按作业要求编队、放宽练度检查或使用当前编队。确认三星后可自动为社区原作业点赞。
- **把作业交给 MaaCore 执行**，整理动作序列、耗时和任务链状态，写成结果 JSON；
- **一条龙 `auto`**：选关卡 → 挑作业 → 保存 → 执行；
- 读 box，判断"这份作业我**缺谁**、谁**练度不够**、哪些信息**未知**"；
- 缺员时按**同分支 → 阻挡 → 费用 → 稀有度**给替代建议，并标出风险（范围不同、阻挡变化）；
- 输出人读报告或 `--json` 机器可读结果。

使用已有 box 做校验和分析只需要本地 JSON 文件。

## 桌面窗口

Windows 上双击项目根目录的 [launch-gui.cmd](launch-gui.cmd)，或在项目根目录运行下面的命令。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m copilot gui
```

### 用森空岛扫码

1. 在「干员」页顶部点 **森空岛扫码**，用手机上的[森空岛 App](https://www.skland.com/) 扫描窗口里的二维码，在手机上核对并确认登录。
2. 核对昵称、区服和 UID 尾号，选中要同步的《明日方舟》角色，点 **同步干员**。只读取所选角色的练度。此方式无需一图流 Token、模拟器或 MAA。
3. 看「干员练度」下方的来源和获取时间，再查一名刚升级的干员。刷新时重新扫码。显示的时间是本机获取时间，实际练度以森空岛当次返回为准。

二维码只在本机生成，凭证仅用于本次登录。请勿分享二维码或授权信息。取消、过期或读取失败均保留原 BOX。登录和练度读取使用鹰角与森空岛的在线接口，接口变更时可改用下面的一图流或 MAA 方式。

### 用一图流只读 Token

1. 第一次使用时，打开一图流「我的干员」，登录并导入要查询的明日方舟账号。导入后确认网页能看到该账号的干员。[一图流 · 我的干员](https://ark.yituliu.cn/survey/operators/)
2. 用同一个一图流账号进入「个人中心 → 第三方 API Token」，生成**只读 Token**。[一图流 · 个人中心](https://ark.yituliu.cn/account/home)
3. 将只读 Token 粘贴到窗口顶部的输入框，点击「获取干员」。**BOX 会缓存在 `.runtime`，下次启动自动加载**。程序不保存 Token。要刷新练度，请重新粘贴只读 Token。[一图流接口实现](copilot/yituliu.py)

### 查看 BOX 和找作业

1. 搜索干员名称或 ID，选中左侧一行。右侧可以核对各技能的专精以及每个分支的模组等级。
2. 点「找作业」，输入关卡代号，选择难度并搜索。修改关卡、难度或更新 BOX 后请重新搜索。切换页签时，下方的干员对比和执行按钮跟随当前选中项。
3. 三个页签中的作业都能手动尝试。先看「干员要求对比」，再选演习或正式作战。双击「练度不足 / 缺多人」里的作业或任意剿灭作业只打开预览，执行时请点对应按钮。
4. 在「执行结果」中查看任务状态、动作和星级。点击「停止执行」后，游戏中已经开始的战斗仍需自行退出。

| 来源 | 本地快照 |
| --- | --- |
| 森空岛 | `.runtime/OperBoxData.skland.json` |
| 一图流 | `.runtime/OperBoxData.yituliu.json` |
| MAA | `.runtime/OperBoxData.json` |

「找作业」和「AI 生成」使用当前 BOX。下次打开时，优先加载森空岛和一图流中最后修改的有效快照，其次读取 MAA。每种来源只保留最近一份，切换角色前可点「另存 JSON」备份。文中命令行示例的 `--box` 路径也可以换成上表中对应的文件。

用 GUI 试借助战时，先在游戏中进入对应关卡，点「演习」并停在「开始演习」的编队页。再从「找作业」打开「借 1 人」页签，在「助战候选」列查看人选。此页默认勾选「允许借 1 人」。如果想用自己的低练度干员，可以取消勾选并选择「放宽练度检查」，再点「抄这份（演习）」。如果之前用 `--maa-dir` 指向另一套 MAA，给 GUI 配置同一目录，方法见[配置文档](配置文档.md)。

一图流读取的是网站保存的快照，账号练度变化后，先在网页重新导入，再从窗口获取。

如果窗口打不开，可以在终端运行 `python -m tkinter` 检查当前 Python 是否提供 Tkinter。出现「没有练度快照」时，回「我的干员」核对账号导入是否成功，并确认 Token 来自保存该快照的一图流账号。

## 分析作业

用桌面窗口生成的一图流 box 分析 `1-7` 样例。也可以把作业路径换成自己的 JSON，并将 `--box` 指向另存的文件。

```powershell
python -X utf8 -m copilot check .\samples\job_demo_1-7.json --box .\.runtime\OperBoxData.yituliu.json
```

项目自带简化 box，可直接离线试跑分析和测试。

```powershell
cd arknights-ai-copilot

# 对照 box 分析一份作业
python -X utf8 -m copilot check samples\job_demo_1-7.json --box samples\box_demo.json

# 使用自动找到的本地地图检查作业，不连接模拟器
python -X utf8 -m copilot validate samples\job_demo_1-7.json

# 跑测试
python -m unittest discover -s tests -v
```

`validate`、`check`、`adapt` 与 `run --dry-run` 会读取当前难度对应的 MAA 本地地图，检查部署坐标、地图边界、禁用格、地面和高台类型。没有地图时仍检查坐标格式，并提示跳过了哪些项目。按坐标使用技能或撤退时，只核对坐标和边界。

`validate` 和 `check` 支持用 `--maa-dir` 指定 MAA 目录，也可用 `--stage-data` 指定本地地图 JSON（`tiles` 或 `mapData`）。普通和突袭地图分别校验。对通用作业，指定 `--difficulty four_star` 即可检查突袭地图。

示例 BOX 缺少能天使。运行上面的 `check` 命令可以看到替代建议。

```
关卡：1-7
编队：6 人（必选 6，可选组 0）　轴：费用轴（costs）

缺员 1 处，练度不足 0 处。请先调整编队。

【可用】5 人
  ✔ 桃金娘（精2 Lv60 潜2）
  …

【缺员】1 处
  ✘ 能天使　[必修]　未持有
     1. 白金（狙击 5★ 费用11 阻挡1）；同分支、阻挡一致、费用-1
     2. 蓝毒（狙击 5★ 费用11 阻挡1）；同分支、阻挡一致、费用-1
     3. 克洛丝（狙击 3★ 费用9 阻挡1）；同分支、阻挡一致、费用-3
```

## 按关卡找作业

给定关卡代号和 BOX，优先比较缺员与明确的练度差距，再考虑待核对项、默认建议和作业质量。质量分综合评分、好评率、赞踩、浏览和评论。**默认只列评分人数足够的作业**，加 `--all` 才看没被验证过的新作业。

### 作者没有写练度时

在「找作业」或「设置」页点击 **练度标准**，可修改各星级的建议值。保存后重新搜索，或点「恢复默认」再保存。GUI 与命令行共用本机的 `config/training.local.json`。

| 干员星级 | 精英阶段 | 等级 | 技能等级 |
| --- | --- | --- | --- |
| 三星 | 精一 | 55 | 7 |
| 四星 | 精二 | 1 | 7 |
| 五星 | 精二 | 40 | 7 |
| 六星 | 精二 | 60 | 7 |

- 按每名干员分别判断。作者只写部分要求时也沿用原值。未写要求时才按星级推荐，默认不要求专精、模组和潜能。一、二星及星级未知的干员不套用此表。
- 指定精英阶段时，晋升到更高阶段即满足原阶段的等级要求。例如精二 1 级满足精一 60 级。技能解锁条件、作者指定的技能等级和模组仍单独核对。
- 例如作业未给桃金娘设置要求，BOX 中她为精一 60 级、技能 7 级。界面显示「建议演习」，可以用自己的桃金娘尝试。若还缺极境，助战位只用于极境。可选组按最适合的候选计算一次。
- 默认值只影响推荐与提示，不写回作业，不触发借人，也不拦截正式执行。剿灭没有演习，显示「低于建议」时请先核对阵容。

### 搜索示例

```powershell
python -X utf8 -m copilot search H8-4 --box .runtime\OperBoxData.yituliu.json
```

```
关卡：H8-4「狂夜行动-4」普通（hard_08-04）
作业站：共 34 份，取回 20 份

   #         ID    编队    缺员    练度    未知    评分  标题
   1     109967       4       0       0       0       0  第八章 怒号光明 - H8-4 - 狂夜行动-4
   2     103603      12       0       2       0       7  [H8-4] 逻各斯单核(先看简介) 挂件兼容高中低配
   3      70416      12       1       0       0      10  第八章 怒号光明 - H8-4 - 狂夜行动-4 遥单核挂机

最接近可抄：#109967（可直抄）第八章 怒号光明 - H8-4 - 狂夜行动-4
```

- 关卡支持显示代号 `1-7`、中文名 `暴君`、内部 ID `main_01-07`；同一代号有普通/突袭时用 `--difficulty 突袭`（或 `four_star`）。
- **难度会区分**：作业站用作业自己的 `difficulty` 字段标注（1 普通、2 突袭、3 通用）。搜普通时只显示支持普通/通用的作业，搜突袭时只显示支持突袭/通用的作业；GUI 关卡框旁边有「普通 / 突袭·磨难」下拉。
- **剿灭**可用具体地图名或 camp ID，例如 `龙门外环`、`camp_02`。命令行搜索 `剿灭` 会列出全部剿灭地图。请手动进入编队页，点「抄这份（剿灭·耗理智）」。剿灭没有演习，也不支持 `--navigate` 自动导航。
- **MAA 地图资源**：执行时如果 MAA 的 `overview.json` 里没有这张新地图，程序会先尝试从 MAA `dev-v2` 资源自动补 tile 和索引；补不到才提示更新 MAA。随包已经补了 DS-EX-1～8。
- **关卡索引是随包快照**（`data/stages.json`）。新活动、EX 关卡搜不到时，CLI / GUI 会自动尝试下载最新 `stage_table.json` 并重建一次索引；也可以手动运行 `scripts\update-stages.ps1`，或在「设置」页点「更新关卡索引」。
- 三类结果分别是 **可直接抄 / 无需助战**（没有明确的编队缺口）、**借 1 人**（只差 1 个编队项，执行时尝试借助战补齐）和 **练度不足 / 缺多人**（本地 BOX 显示缺员和练度不足合计至少 2 项，可手动尝试）。
- 列表接口只返回编队，**不含动作**；`--save` 会再请求一次详情，把完整作业写到本地。
- `--pages` 多翻页，`--top` 控制展示条数，`--json` 给程序用。

```powershell
python -X utf8 -m copilot search 1-7 --box .runtime\OperBoxData.yituliu.json --limit 20 --top 8
python -X utf8 -m copilot search 1-7 --box .runtime\OperBoxData.yituliu.json --save .runtime\job_101217.json
```

> 排名只代表「编队和你对得上」，**不代表能三星**——站位、时序、技能轴仍要演习验证。

### 游戏里已经升级或抽到干员，BOX 还没同步

在「练度不足 / 缺多人」里选中作业，查看下方的「干员要求对比」。例如 BOX 显示两名干员练度不足，但你已在游戏里升级，就可以停在该关的「开始演习」编队页，点击 **尝试演习**。

- 第三个页签默认使用自己的干员。如果实际还差一人，可以勾选 **允许借 1 人**。换作业、切换页签或重新搜索后会取消勾选。
- 点击「尝试正式（耗理智）」或「尝试剿灭（耗理智）」会先要求确认。剿灭没有演习，需手动进入该关编队页。
- 尝试时把原作业交给 MAA，保留作者要求和本地分类。不会刷新 BOX。实际仍缺多人、技能未解锁或练度不符时，MAA 可能无法编队。

### 练度不够时如何演习

「找作业」顶部的「编队」下拉框决定本次如何调用 MaaCore。三个选项都保留原作业 JSON、分类和练度对比。切换作业后请核对当前模式和借人选项。

| 编队模式 | 适用情况 | 交给 MAA 的参数 |
| --- | --- | --- |
| 按作业要求（默认） | 让 MAA 按作者要求自动编队 | `formation=true`，`ignore_requirements=false` |
| 放宽练度检查 | 想用同精英阶段但等级、技能等级、专精或模组未达标的干员试跑 | `formation=true`，`ignore_requirements=true` |
| 使用当前编队 | 你已在游戏里选好干员、技能、模组与助战 | `formation=false`，不让 MAA 自动借人 |

例如作业写了精二 60 级、技能专三，自己的干员只有精二 40 级、专一。先选「放宽练度检查」，取消「允许借 1 人」，然后在对应关卡的演习编队页尝试。精英阶段不够或指定技能尚未解锁时，自动编队仍可能失败。使用当前编队也无法解锁技能或补上缺失的干员，费用和技能时序仍需演习验证。

**为什么有些作业会查练度？** 本工具直接调用 MaaCore，MAA 窗口里的作业选项不会同步到这里。MAA 6.21.4 会读取作业写明的条件，没写等级或已经晋升到更高阶段时，就不会按原阶段的等级数字拦截。放宽检查后，同阶段等级、技能等级不足或未能选中模组时可以继续尝试，但精英阶段不足、找不到技能仍会受限。详见 [MAA 自动编队判断](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.21.4/src/MaaCore/Task/Miscellaneous/BattleFormationTask.cpp#L605-L749)。

本工具用本地 BOX 做排序，不向 MaaCore 传 `operbox_data_path`。MAA 自己开启干员数据辅助编队时还会先用快照做一次匹配，详见 [MAA 作业预检](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.21.4/src/MaaCore/Task/Interface/CopilotTask.cpp#L63-L105)。查看「执行结果」中的 `formation_issues` 可以定位 MAA 报告的干员及差距。放宽后出现差距记录仍有可能通关。

### 三星后自动点赞

「找作业」默认勾选 **三星后自动点赞**，可在执行前取消。命令行 `auto` 可加 `--no-auto-like` 关闭本次点赞。仅对本次从作业站下载、内容未改的社区作业生效。

- 演习或正式作战都要求任务正常完成，且结算回调或本次日志确认三星。放宽练度或使用当前编队时也按同一标准判断。
- 失败、低星、停止、超时、无法确认战果或关卡不符时不提交。预览、只下载、单独运行本地 JSON 和 AI 草稿不评价参考作业。程序没有点踩操作。
- 仅向作业站发送作业 ID 和 `Like`，不附带一图流 Token、BOX、截图或报告。接口格式参考 [MAA 官方客户端](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.21.4/src/MaaWpfGui/Helper/CopilotHelper.cs#L96-L104)。
- 可在执行结果的 `community_feedback` 中查看是否成功。本机按作业 ID 去重，作业站拒绝或请求超时会显示「未确认」，保留记录且不自动重试。反馈失败不影响战果。

## 交给 MAA 执行（v0.3）

把作业交给 MaaCore 跑，并把回调整理成结果 JSON。

| 模式 | 前提 | 消耗 |
|---|---|---|
| 演习（默认） | 游戏停在「演习」的编队页 | 演习券 |
| 导航 `--navigate` | 游戏停在任意地图界面 | 理智 |

```powershell
# 读取作业，检查动作、MAA Core、Python SDK、ADB 文件及连接地址，不连接模拟器
python -X utf8 -m copilot run .runtime\job_101217.json --dry-run

# 演习执行
python -X utf8 -m copilot run .runtime\job_101217.json

# 一条龙：挑作业 → 保存 → 执行
python -X utf8 -m copilot auto 1-7 --box .runtime\OperBoxData.yituliu.json

# 一条龙但只挑作业不执行
python -X utf8 -m copilot auto 1-7 --box .runtime\OperBoxData.yituliu.json --dry-run

# 手动尝试。把 101217 换成该关搜索结果中的 ID，先只下载，准备好演习后去掉 --dry-run
python -X utf8 -m copilot auto 1-7 --box .runtime\OperBoxData.yituliu.json --job-id 101217 --dry-run

# 用上面选中的作业尝试低练度演习，本次不点赞。请先在游戏里进入演习编队页
python -X utf8 -m copilot auto 1-7 --box .runtime\OperBoxData.yituliu.json --job-id 101217 --ignore-requirements --no-auto-like

# 已在游戏中配好队伍时，可改用当前编队执行本地文件
python -X utf8 -m copilot run .runtime\job_101217.json --manual-formation
```

结果默认写到 `.runtime/maa-runs/*.json`：

```json
{
  "maa_status": "completed",
  "outcome": "unknown",
  "stars": null,
  "actions": [
    { "action": "Deploy", "target": "桃金娘", "elapsed_time": 1200 }
  ],
  "elapsed_seconds": 92.4
}
```

- `actions` 来自 MAA 的 `CopilotAction` 回调，能看出走到第几步、卡在哪一步。
- **星级**优先采用 MAA 的 `StageDrops` 回调。缺少回调星级时，程序检查本次运行的日志模板分数。执行过动作后任务中断，还会尝试把截图存入 `.runtime/maa-runs/` 辅助判断。证据不足时保留 `unknown`，请核对游戏结算画面。
- `maa_status` 记录任务链状态，`outcome` 记录战果。报告中的 `star_source` 标明实际采用的星级来源，`last_action` 记录最后一条动作回调。
- **不要自己再追加结算检查任务**：那会排在已经返回关卡页之后，永远等不到结算画面（v0.3 初版踩过这个坑）。
- `auto` 未指定作业时优先选择编队和练度已确认的作业。加 `--borrow` 后，允许选择只差一项的作业。两种方式都不会自动挑选第三个页签中的作业。
- `auto --job-id` 手动指定当前搜索结果内的作业，即使本地 BOX 显示缺员或练度不足，也会尝试执行。默认不借人，需要时加 `--borrow`。命令行不会弹出确认窗口，使用 `--navigate` 或执行剿灭会消耗理智。
- GUI 用「待核对」标记无法确认的明确要求。命令行 `auto` 会跳过这种候选，`auto --dry-run` 仍允许下载。手动核对后可用 `--job-id` 指定作业。仅缺少星级建议所需的数据时，显示「默认待核对」，仍参与推荐。
- `check --json` 的 `playable` 表示静态校验通过且明确要求满足。星级建议单独记录在 `default_checks` 中。`check` 和 `search` 的 JSON 中，`below_default` 列出低于建议的干员，`default_unknown` 列出建议值对应资料缺失的干员。
- 单独跑一份作业时也可以加 `--borrow` 开启助战。

## 方案一 · 改写参考作业

用项目自带的样例 box，把 `1-7` 示例中的能天使换成使用二技能的蓝毒。在项目根目录运行。

```powershell
python -X utf8 -m copilot adapt samples\job_demo_1-7.json --box samples\box_demo.json --replace 能天使 蓝毒 --skill 2 -o .runtime\job_demo_1-7_draft.json
```

只传入作业和 `--box` 时，`adapt` 会筛查原作业。显式指定替代时，当前支持改一名同职业的必选干员，更新具名动作，保留站位、朝向和触发条件。原干员的专属练度要求会移除。输出使用新文件，标记为未演习。

示例的 6 个部署点已通过本地 `1-7` 地块检查，费用、时序和通关效果尚未实战验证。使用自己的参考作业时，换成对应 JSON 和自己的 BOX，先用 `check` 查看替代建议，再核对新干员的技能用法、费用和触发条件。

## AI 生成作业

### 在 GUI 测试

1. 双击项目根目录的 `launch-gui.cmd`。在「找作业」填 `1-7`，选择难度，点「AI 生成作业」。生成页会沿用关卡、难度和当前 BOX。
2. 点「检查生成资料」。无需 API Key，能查看干员数、地图、敌人波次和参考作业。程序按关卡、难度和 BOX 自动筛选最多三份参考，**优先评分人数足够、质量分高的作业**，下载完整作业。在「参考 JSON」页签切换作业 ID 即可查看原文件。
3. 填 **DeepSeek API Key**，点「开始生成」。模型固定使用 `deepseek-flash` 和 DeepSeek 官方地址。也可以直接生成，程序会自动准备资料。如果关卡和干员快照没有变化，生成时沿用刚检查到的参考。 [DeepSeek 接口文档](https://api-docs.deepseek.com/)
4. 打开「作业预览」，核对干员技能、站位、朝向和每步的触发条件。切换关卡、难度、BOX 或关卡资料后，旧草稿可以另存，但不能直接用来演习。
5. 在游戏中进入对应关卡，点「演习」，停在能看到「开始演习」的编队页。回到生成窗口点「交给 MAA 演习」，确认目标关卡。完成后在「演习结果」查看 MAA 任务状态、已记录动作和星级。每次演习自动存一份作业到 `.runtime/generated` 和一份报告到 `.runtime/maa-runs`，可从结果页查看路径。

点击生成会向 DeepSeek 发送干员及已知练度、关卡资料和参考作业中的编队与动作。API Key 仅用于接口鉴权。

生成器只使用 BOX 中已持有的干员，输出固定编队，支持部署、技能、撤退、二倍速等常规动作。程序会校验关卡、持有情况、动作和已知地图上的部署坐标。生成结果标记为「AI 草稿」，需要演习才能确认战斗效果。 [MAA 战斗流程协议](https://docs.maa.plus/zh-cn/protocol/copilot-schema.html)

### 在命令行使用

在项目目录用 PowerShell 7 运行以下命令。没指定 `--box` 时使用与 GUI 相同的快照优先顺序。

```powershell
$env:COPILOT_API_KEY = Read-Host -MaskInput 'DeepSeek API Key'
python -X utf8 -m copilot generate 1-7 -o .runtime\generated\1-7-ai.json
Remove-Item Env:COPILOT_API_KEY
```

默认自动查找同关参考。调试时可以用 `--reference-id` 指定同关作业 ID，或用 `--reference` 指定本地参考作业。两项都可重复填写。用 `--stage-data` 提供同关详情 JSON，用 `--difficulty four_star` 选择突袭或磨难。

准备演习时，在游戏中进对应关卡并停在「开始演习」编队页，然后运行下面的命令。

```powershell
python -X utf8 -m copilot run .runtime\generated\1-7-ai.json
```

## 数据

`data/operators.json`（441 名干员，87 KB）由脚本从
[Kengxxiao/ArknightsGameData](https://github.com/Kengxxiao/ArknightsGameData) 的 `character_table.json` 裁剪而来：

```powershell
python scripts/trim_operators.py data\character_table.json data\operators.json
```

字段：`id / name / profession / sub_profession / rarity / block / cost / range_id / trait`。
原始表（15 MB）已在 `.gitignore` 里，不入库。数据版权归鹰角网络，仅本地研究使用。

box 支持简化 JSON、MAA 的 `own_opers` 缓存和干员识别界面导出的 JSON 数组。[简化 box 样例](samples/box_demo.json)

## 自动获取账号 box

### 森空岛命令行

下列命令会打开桌面扫码窗口。默认文件与 GUI 相同，也可用 `--output` 指定另一个文件。扫描完成后，第二条命令可以离线核对一份样例作业。

```powershell
.\.venv\Scripts\python.exe -X utf8 -m copilot fetch-box --source skland
.\.venv\Scripts\python.exe -X utf8 -m copilot check .\samples\job_demo_1-7.json --box .\.runtime\OperBoxData.skland.json
```

### 一图流命令行

脚本也可以使用同一份一图流数据。以下示例在 PowerShell 7 运行，默认写入 `.runtime/OperBoxData.yituliu.json`。

```powershell
$env:YITULIU_READ_TOKEN = Read-Host -MaskInput '一图流只读 Token'
try {
    python -X utf8 -m copilot fetch-box --source yituliu
} finally {
    Remove-Item Env:YITULIU_READ_TOKEN -ErrorAction SilentlyContinue
}
```

快照保留技能专精、模组 ID、分支和等级。`check`、找作业和 AI 草稿校验都会读取 `equips` 中对应分支的等级。等级为 0 表示未开启。缺少分支记录或只有模组 ID 时显示待核对。

作业的 `requirements.module` 指定分支，`module_level` 指定最低等级。按 [MAA 战斗流程协议](https://docs.maa.plus/zh-cn/protocol/copilot-schema.html) 和[游戏模组数据](https://github.com/Kengxxiao/ArknightsGameData/blob/master/zh_CN/gamedata/excel/uniequip_table.json) 对应如下。协议把模组等级标为暂不支持，本项目会先在本地核对等级。

| 作业编号 | -1 或省略 | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|---|
| 分支要求 | 不限 | 不带模组 | X | Y | A | D | B |

例如，作业要求 `{"module": 2, "module_level": 2}` 时，只有 Y 模组达到 2 级才满足。若 X 模组 3 级、Y 模组 1 级，界面会标记 Y 模组练度不足。AI 草稿只能指定 BOX 已确认开启的分支和已达到的等级。

### MAA 截图识别

让模拟器运行已登录的《明日方舟》，在非作战界面保持桌面 MAA 任务空闲。以下命令在项目根目录运行。

```powershell
python -X utf8 -m copilot fetch-box
python -X utf8 -m copilot check .\samples\job_demo_1-7.json --box .\.runtime\OperBoxData.json
```

`fetch-box` 从 MAA 当前档案读取连接参数，返回游戏首页后调用 MaaCore 的 `OperBox`。识别完成后保存持有状态、精英化、等级和潜能。默认输出 `.runtime/OperBoxData.json`，可用 `--output` 改路径。任务失败、超时或缺少完成回调时保留原文件。截图识别可能漏掉干员或读错个别数值。[MAA 回调协议](https://docs.maa.plus/zh-cn/protocol/callback-schema.html)

可用 `--maa-dir` 或 `MAA_DIR` 指定 MAA 安装目录，缺省时使用 `tools/MAA`；也可通过 `--adb`、`--address` 和 `--connection` 直接给连接参数。

## 目录

```
arknights-ai-copilot/
├─ copilot/                # 主包
│  ├─ gui.py               # 干员、作业、执行结果和设置
│  ├─ gui_generate.py      # AI 资料检查、生成和演习
│  ├─ generation_context.py # 关卡、BOX、参考作业
│  ├─ generate.py          # AI 作业草稿和校验
│  ├─ yituliu.py           # 一图流账号练度接口
│  ├─ skland.py            # 森空岛授权、绑定角色与练度转换
│  ├─ gui_skland.py        # 本机扫码和角色选择窗口
│  ├─ maa.py               # MaaCore 截图识别
│  ├─ maa_run.py           # 单关执行、动作回调和星级证据
│  ├─ practice.py          # AI 草稿演习报告
│  ├─ box.py               # 共用的 box JSON 保存
│  ├─ model.py             # 作业数据模型（Job / Oper / Group / Action）
│  ├─ validate.py          # 静态校验
│  ├─ deployment.py        # 地图读取、坐标与地块校验
│  ├─ roster.py            # box 读取与练度判定
│  ├─ operators.py         # 干员主数据
│  ├─ substitute.py        # 缺员替代评分
│  ├─ analyze.py           # 作业 × box 分析
│  ├─ stages.py            # 关卡代号 → 内部 ID
│  ├─ prts.py              # 作业站查询、下载与点赞
│  ├─ feedback.py          # 三星核对、点赞及本机去重
│  ├─ candidates.py        # 候选作业排序
│  ├─ plan.py              # 单关检索和作业下载核对
│  └─ cli.py               # python -m copilot
├─ data/
│  ├─ character_table.json # 原始表（已 gitignore）
│  ├─ stage_table.json     # 原始关卡表（已 gitignore）
│  ├─ operators.json       # 裁剪后的干员表
│  ├─ module_branches.json # 模组分支对照表
│  └─ stages.json          # 裁剪后的关卡索引
├─ samples/                # 演示作业与 box
├─ launch-gui.cmd          # Windows 双击启动窗口
├─ scripts/                # trim_operators.py / trim_stages.py
├─ tests/
├─ docs/                   # 下载清单
└─ tools/MAA/              # MAA 6.21.4 本地副本（已 gitignore）
```

## 如何判断一份作业能否使用

1. 先看 BOX 对比，核对缺员、技能专精和模组分支。缺一项时可尝试借助战。
2. 查看地图和动作校验结果。替换干员或生成草稿后，重点核对费用、站位和时序。
3. 在演习中验证。结果页的任务链状态、最后动作和星级可以帮助定位失败原因，通关效果以游戏结算为准。

## 四条边界（自用与开源都守）

1. **验证过才算作业**：`执行器结束 ≠ 三星通关`，以结算画面为准。
2. **标注来源**：AI 改的、AI 生成的，写清楚，不冒充手工作业。
3. **不刷作业站**：工具自用可以，不批量上传、不污染 prts.plus。
4. **高难留给人类**：危机合约、肉鸽登顶这类"含金量"内容，不做自动生成与代打。

## 运行环境

| 组件 | 状态 | 说明 |
|---|---|---|
| Python 3.11+ | 已验证 | 桌面窗口使用 Tkinter，无额外 Python 包 |
| MAA | 可选 | 用于截图获取基础练度及后续演习验证 |
| 干员主数据 | ✅ `data/operators.json` | 441 人 |
| 安卓模拟器 | 可选 | MAA 截图识别及后续演习验证使用 |
| DeepSeek API | 生成时使用 | 官方地址和 `deepseek-flash` |

MAA 执行前提（官方要求）：**稳定 60 帧** + 触控模式 Minitouch / MaaTouch（MuMu 用触控增强）+ 1920×1080。
