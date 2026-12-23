# 围读 · Reading Circle

读小说时遇到一个想不通的决定，你可以停下来问问当事人，再请另一位角色加入讨论。打开分屏后，左边读原文，右边聊天。点回答下的段号，就能回到书里核对。

**[下载技能包 reading-circle.zip](https://github.com/7104-999/reading-circle/raw/refs/heads/main/reading-circle.zip)** · [下载源代码与测试](https://github.com/7104-999/reading-circle/raw/refs/heads/main/reading-circle-source.zip) · [MIT 许可证](LICENSE)

## 灵感与致谢

感谢小红书博主 **Plustar** 的视频[《ai陪读｜谁说百年孤独读不懂？》](https://www.xiaohongshu.com/explore/6ae4a29d0000000025000a67)。先跟一个书中人物私聊，再请另一个人一起讨论，这个读法给了我们启发。「围读」是我们独立实现的 Agent Skill。原视频和《百年孤独》电子书均未收入仓库。若小红书链接提示登录，可在站内搜索作者和视频标题。

## 第一次试读《百年孤独》

打开 WorkBuddy 新对话，拖入自己的《百年孤独》电子书。没有文件时，贴一小段原文也能在对话里试读。安装包里的[试读指南](examples/百年孤独试读指南.md)只提供问法，不含小说正文。

> 用「围读」打开我提供的《百年孤独》。从第一段开始，打开分屏。让我和刚出场的人物聊聊，别剧透。

如果已经在读，把下面的省略号换成你读到的最后一句。不同译本的段号和人物译名可能不同。

> 读到“……”就停。只聊读过的部分，回复时标明段号，让我能回到原文核对。

<details>
<summary>已经读到两桩婚事？试试从私聊到群聊</summary>

1. 点「阿玛兰妲」，问她“父亲知道你也喜欢皮埃特罗吗？”
2. 点「再叫一个人」，邀请父亲。“您定下婚事时，问过女儿的心意吗？”
3. 点回复下的段号，回到书里核对。读者知道的事，父亲当时也知道吗？

<img src="preview.png" width="432" alt="围读中阿玛兰妲与父亲的群聊示例，人物台词为 AI 演绎">

图中段号只对应这次试读的版本，人物台词由 AI 演绎。回到原来的私聊，之前的对话还在。

</details>

用左右方向键翻段，选中一小段可以加入提问。在有本地语音的设备上可以点「听」。换其他书时，直接拖入自己的文件即可。重新打开同一份书，会恢复这本书的阅读进度。

## 在 WorkBuddy 中安装

下载上面的 `reading-circle.zip`，保留压缩包。在 WorkBuddy 的「技能」页点「添加技能」，选择「上传技能」，导入这个 ZIP。若列表未刷新，重启 WorkBuddy 后新开对话。

也可以把解压出的 `reading-circle` 文件夹放到 `~/.workbuddy/skills/`。检查文件路径为 `~/.workbuddy/skills/reading-circle/SKILL.md`。读取电子书和打开分屏需要 Python 3.9 或更高版本。

## 在其他 Agent 中安装

如果你的 Agent 支持 [Agent Skills](https://agentskills.io/specification) 且有联网下载和本地写文件的权限，可以把下面这段话直接发给它。

> 请从 https://github.com/7104-999/reading-circle 下载根目录下的 reading-circle.zip，检查压缩包里的 SKILL.md 和脚本。按你支持的安装方式，把完整的 reading-circle 文件夹装入你的个人技能目录。已存在同名技能时先告诉我。检查 Python 版本，安装后用我提供的《百年孤独》试读。没收到文件时，请我上传电子书或粘贴一段原文。

手动安装时，解压 `reading-circle.zip`，将整个 `reading-circle` 文件夹放入该 Agent 文档指定的技能目录，刷新技能列表或新开会话。确认下列文件都保留在同一文件夹中。

```text
reading-circle/
├── SKILL.md
├── LICENSE
├── scripts/
├── references/
├── web/
└── examples/
```

各家 Agent 的技能目录可能不同。只支持上传 ZIP 的客户端请使用技能导入功能。无法运行本地脚本时，可以把已读的一小段贴进对话，直接邀请角色讨论。分屏需要宿主支持本机服务和等待回复。

## 哪个模型在回答

默认由 WorkBuddy 或其他宿主 Agent 的当前任务负责回答，无需另外填模型密钥。分屏通过本地问题队列传递问题，任务等待超时后，回到 WorkBuddy 说 **接着陪读**。如果宿主不支持后台进程或等待命令，直接在对话框里共读即可。单独启动网页只开启阅读器，不会启动一个大模型。

需要连续自动回答时，可自行配置兼容 Chat Completions 的模型服务。在本机环境设置 `CIRCLE_ENDPOINT`（完整 HTTPS 地址，或本机 HTTP 地址，含 `/v1/chat/completions`）、`CIRCLE_MODEL` 以及服务所需的 `CIRCLE_API_KEY`。只在希望将问题、当前房间近期对话和已读相关选段发给该服务时启用 `--api`。不要把密钥写入仓库或聊天。

若已配置独立模型接口，可在解压后的技能目录运行以下命令。把路径换成自己的文件路径。首次打开从第一段开始，再次打开会恢复进度。

```sh
python3 scripts/circle.py open "/你的电子书目录/百年孤独.epub"
python3 scripts/circle.py serve --api
```

## 文件、进度与边界

- 支持未加密的 EPUB、TXT、Markdown、DOCX、HTML 及可提取文字的 PDF。macOS 可用 PDFKit，其他系统可装 pypdf 或 pdftotext。扫描件需先 OCR。MOBI、AZW、AZW3 另需 Calibre 的 ebook-convert。不会绕过 DRM。
- 脚本将电子书解析为阅读段，超长段会拆分。PDF 可能按行分段，保留物理页码。未读目录标题默认隐藏。书本身若含前言剧透，请选择合适的版本。
- 按文件内容区分书籍。解析后的正文、人物和聊天以明文保存在本机 `~/.reading-circle/`，可用 `READING_CIRCLE_HOME` 指定其他位置，建议放在非同步的私人目录。想清除某一本，先关闭阅读服务，再移除对应书号的 .db 文件。原书不变。分屏仅监听 127.0.0.1，链接含随机访问码，请勿分享。服务连续两小时没有收到有效请求后退出。
- 传给模型的上下文按进度截断，单聊和群聊分别保存。回退会隐藏后面的历史。角色台词都是演绎，模型可能记得原著或产生错误推断。段号用于核对场景，不能证明每句话。敏感私聊请另开宿主会话，以免同一模型会话记住先前对话。
- 在源码目录运行 `python3 -B -m unittest discover -s tests -v` 检查解析、进度、会话隔离和本地接口。接口测试使用模拟模型响应，无需付费调用。

## 欢迎一起开发

「围读」还在改进。欢迎通过 [Issues](https://github.com/7104-999/reading-circle/issues) 反馈问题或建议，也欢迎通过 [Pull requests](https://github.com/7104-999/reading-circle/pulls) 改进代码、文档和试读指引。反馈时只需描述书名、版本、操作和遇到的问题，请勿上传整本书、私人对话或本机阅读链接。

## 许可证

本项目采用 [MIT 许可证](LICENSE)。欢迎使用和改进，重新分发时请保留版权声明和许可文本。
