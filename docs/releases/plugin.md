## 战舰世界·随机战舰 v1.0.0

下载 `astrbot_plugin_wows_randomship-v1.0.0.zip`，在 AstrBot 插件管理中选择本地安装。也可以通过本仓库地址安装，仓库根目录就是插件入口。

统一项目名称与介绍，版本重新从 1.0.0 开始。抽船、帮助、状态和账号操作默认输出重新设计的图片卡片；渲染或平台发送图片失败时自动转文字。随包分发中文字体，Linux/Docker 无需另行下载字体。

支持 `/随机战舰 更新港口`，以及公开船池刷新后重复登录获取完整港口；已验证用户也能直接再次授权。包含一次性 state、绑定账号检查和 Django 网页自动回跳。

运行要求：AstrBot >=4.29.4,<5、Python >=3.12。插件内部名称及数据目录仍为 `astrbot_plugin_wows_random_ship`，升级前备份账号数据。

若需要浏览器自动完成授权，请另行部署 **Django 后端发行版 `backend-v1.0.0`**。本插件发行包不包含 Django 后端。

- 使用说明：https://github.com/dhc316/astrbot_plugin_wows_randomship/blob/main/docs/PLUGIN.md
- Django 发行版：https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/backend-v1.0.0
- `.sha256` 文件用于验证下载完整性。
