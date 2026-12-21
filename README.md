# 跨校校园助手开发工具包

把本校的作息、校历和课表格式交给本地 AI Agent，就能从一份虚构样例开始，做出 **可直接打开的离线课表网页** 或 **独立的 Android 工程**。也可以只用 Python 命令完成生成和校验。

> **使用前请阅读[使用许可与责任声明](LICENSE)。** 本项目独立开发，不代表任何学校。使用者和后续运营者应自行核实权限、验证结果并承担各自行为的责任。在适用法律允许的最大范围内，提供者按现状提供本工具，不作保证，不对使用或分发产生的损失承担责任。依法不得免除的责任除外。

[交给本地 Agent](AGENTS.md) · [跨校适配指南](references/adaptation.md) · [授权核查](references/authorization.md) · [学校适配表](assets/school-review.md)

## 先看效果

打开发布页 **Releases**，下载 `campus-demo.html` 后用浏览器打开。切换虚构学校和教学周，就能看到两套作息、单双周、停课补课和冲突课程。演示文件无需安装、登录或联网。

![两所虚构学校的离线课表演示。周三停课，周六补课，周五两门课同时显示](references/preview.png)

## 用本地 Agent 开始

1. 在 **Releases** 下载 `campus-assistant-builder-v1.0.0.zip`，或通过 **Code → Download ZIP** 下载仓库。可用发布页附带的 `SHA256SUMS.txt` 核对指定的发布附件，GitHub 自动生成的源码压缩包不在校验清单内。解压后找到包含 `SKILL.md` 和 `scripts` 的目录。
2. 用本地 Agent 打开这份目录和一个独立的开发工作区。如果 Agent 支持技能目录，可按其说明加载完整的 `campus-assistant-builder` 文件夹。如果只支持普通对话，请将 [AGENTS.md](AGENTS.md) 和 [SKILL.md](SKILL.md) 作为上下文提供。
3. 复制下面这段指令。先用样例试跑，核实校历和字段后再生成自己的版本。

```text
请阅读 AGENTS.md 和 SKILL.md，给我做一款适合本校的离线校园助手。
先用两套虚构样例验证，再把我提供的公开校历、作息和虚构 CSV 映射到学校配置。
优先交付可以用浏览器直接打开的课表网页。若我指定 Android，再生成对应工程。
保留课名、教师、教室和时间，验证单双周、补课、冲突、误导入和清空。
未确定的校历规则列成待核实项。成绩和图书馆仅做模拟，不收集账号，不接入真实系统。
把输出放到工具包之外的新目录，列出能直接打开的文件、测试结果和未验证事项。
```

不绑定特定模型、插件、云账号或 API 密钥。能读取文件和执行命令的 Agent 可以直接操作。仅能对话的模型可以生成配置和命令，实际执行仍需本地环境。使用前检查 Agent 是否会把工作区内容发往外部服务，不要把真实个人课表交给模型。

## 不用 Agent 也能运行

安装 Python 3.10 或更新版本。在解压后的工具包根目录打开终端，执行下列命令。除 Python 标准库外，脚本无需安装其他依赖。部分系统需将 `python` 换为 `python3` 或 `py -3`。

```sh
python -B scripts/test_campus.py
python -B scripts/campus.py demo --out ../campus-demo
```

打开 `../campus-demo/preview.html` 看两校预览。要体验实际导入，在 `breeze` 或 `island` 子目录中打开 `timetable.html`，选择同目录的 `sample-import.json`。两校文件不可混用。

## 换成自己的学校

**先复制样例。** 中文表头选 `breeze`，英文表头且没有教师列可选 `island`。

```sh
python -B scripts/campus.py init --example breeze --out ../campus-input
```

在生成的目录中修改以下文件。请不要把完成后的适配目录提交回公开仓库。

| 文件 | 需要填写的内容 |
|---|---|
| [profile.json](assets/examples/breeze/profile.json) | 校区代号、学期、时区、首周周一、周数、各节时间、停补课和列名映射 |
| [courses.csv](assets/examples/breeze/courses.csv) | 与表头一致的虚构课程。教师、教室可留空 |
| [school-review.md](assets/school-review.md) | 各功能的使用目的、依据、权限范围、保留与删除方式。未知项保持待核实 |

**然后校验、转换并生成网页。** 所有输出使用新路径，已存在的结果不会被覆盖。

```sh
python -B scripts/campus.py check --profile ../campus-input/profile.json --csv ../campus-input/courses.csv
python -B scripts/campus.py convert --profile ../campus-input/profile.json --csv ../campus-input/courses.csv --out ../local-import.json
python -B scripts/campus.py webapp --profile ../campus-input/profile.json --out ../timetable.html
```

打开 `../timetable.html`，选择 `../local-import.json`。网页仅内置校历配置，不会把导入的课程写回网页或浏览器本地存储。刷新后需重新导入。清空视图不会删除磁盘上的源文件。

**需要 Android 时**再执行以下命令。

```sh
python -B scripts/campus.py project --profile ../campus-input/profile.json --out ../campus-android
```

生成的是 Kotlin 源码工程。按工程中的 `PLAN.md` 准备 JDK 17、Android SDK 36 和 Gradle 9.0.0，在工程根目录运行 `gradle :app:assembleDebug`。首次构建可能联网下载依赖。模板没有网络权限，确认导入后在应用私有区保存一份明文课表，可从应用内清除。

## 功能与限制

| 已实现 | 适用边界 |
|---|---|
| 第一教学周、单双周、连堂、整日调休、冲突检测 | 每套配置对应一个校区、一个学期、一张固定作息表。换季时间和半天调课需要扩展规则 |
| 课程名、教师、地点、时间、按周查看 | 缺失教师时显示“未注明教师”，冲突课程分别保留 |
| 本地 CSV 转换、离线网页、Android 模板 | 不提供教务登录、自动抓取、远程服务或成品 APK |
| 可选模块开发清单 | 考试、提醒、图书馆、成绩、缴费等仅提供实施规划和权限核查点 |

两套虚构基准分别为 **16 周、8 节、78 次课、1 个冲突日** 和 **18 周、10 节、92 次课、无冲突日**。详见[数据格式、测试与扩展方法](references/adaptation.md)。

## 数据和发布责任

- 学校配置会进入网页和应用。仅使用适合公开的非个人配置，真实课表、内部材料、授权证据和签名密钥单独保管。不要在公开反馈中上传这些内容。
- 本工具包的许可不授予校方系统访问、个人信息处理或品牌使用权。涉及真实服务时先核实[各模块的授权条件](references/authorization.md)，不得绕过身份验证或访问限制。
- 课程与考试信息请以学校正式通知为准。请在自己的运行环境中完成测试。发布改编程序时保留适用的[许可及免责说明](LICENSE)，由实际开发者和运营者分别履行自己的义务。
