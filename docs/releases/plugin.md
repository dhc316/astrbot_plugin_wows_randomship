## AstrBot 插件 v4.0.0

下载 `astrbot_plugin_wows_randomship-v4.0.0.zip`，在 AstrBot 插件管理中选择本地安装。也可以通过本仓库地址安装，仓库根目录就是插件入口。

新增 `/随机战舰 更新港口`；支持公开船池刷新后再次登录获取完整港口，也允许已验证用户直接重复登录。修复账号回调校验、写盘失败假报成功、并发图片覆盖和文本降级问题，更新平面 Logo。

运行要求：AstrBot >=4.29.4,<5、Python >=3.12。插件内部名称及数据目录仍为 `astrbot_plugin_wows_random_ship`，升级前备份账号数据。

若需要浏览器自动完成授权，请另行部署 **Django 后端发行版 `backend-v4.0.0`**。本插件发行包不包含 Django 后端。

- 使用说明：https://github.com/dhc316/astrbot_plugin_wows_randomship/blob/main/docs/PLUGIN.md
- Django 发行版：https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/backend-v4.0.0
- `.sha256` 文件用于验证下载完整性。
