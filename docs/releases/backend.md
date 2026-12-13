## Django 网页回跳后端 v4.0.0

下载 `django_wows_callback-v4.0.0.zip`，解压后将其中的 `wows_callback_bridge.py`、`templates/`、`static/` 合并到已有 Django 项目。按包内 README 注册三条回跳路由，并设置 `WOWS_PLUGIN_CALLBACK` 为 Django 能访问的插件内部地址。

本发行版提供处理中、成功、失败及重试页面，支持移动端和 HTTP 页面复制；通过带 CSRF 校验的 POST 调用插件，校验一次性 state，不在 Django 保存 WG 令牌或港口数据。

配套使用 **AstrBot 插件发行版 `plugin-v4.0.0`**。插件的 `callback_public_base` 填 Django 公网地址，不能填内部插件接口地址。

要求：已有 Django 5.2 站点和可访问的插件回调服务。无需替换现有站点 settings.py 或数据库。

- 配置步骤：https://github.com/dhc316/astrbot_plugin_wows_randomship/blob/main/django_backend/README.md
- 插件发行版：https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/plugin-v4.0.0
- `.sha256` 文件用于验证下载完整性。
