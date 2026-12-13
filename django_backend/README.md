# 战舰世界·随机战舰 Django 回跳组件 v1.0.0

配套 AstrBot 插件 v1.0.0。将本包的 `wows_callback_bridge.py`、`templates/` 和 `static/` 合并到现有 Django 项目根目录。

在项目 `urls.py` 中导入并注册：

```python
from wows_callback_bridge import wows_callback_complete, wows_callback_view

urlpatterns += [
    path("wows/callback/<str:qq>/", wows_callback_view),
    path("wows/callback/<str:qq>/<str:state>/", wows_callback_view),
    path("wows/callback/<str:qq>/<str:state>/complete/", wows_callback_complete),
]
```

如果旧的无 state 路由已存在，替换对应视图导入即可，不重复添加该条路由。保留站点其他 URL。

Django `settings.py`：

```python
WOWS_PLUGIN_CALLBACK = "http://127.0.0.1:6187/wows/callback"
```

分开部署时使用 Django 能访问的插件服务名或实际地址，不能用浏览器的公网网页地址替代内部接口地址。未配置时兼容旧版的本机和两个容器候选地址；实际部署建议明确设置。

插件配置中打开 `callback_enabled`，并将 `callback_public_base` 填为这个 Django 站点的外部地址，包含必要的端口。然后重载插件和 Django 进程；静态资源按站点原有方式发布，使用 collectstatic 的部署需重新收集静态文件。

浏览器授权回跳后立即显示处理中，再通过带 CSRF 校验的 POST 完成港口更新。成功显示账号、服务器、舰船数量和时间；无法连接时可重试或复制私聊验证指令。复制按钮兼容 HTTP 页面。旧的无 state 登录链接会提示重新登录。

WG 初次回跳仍可能携带 query 凭证；反向代理的回跳路径请使用不记录 query 参数的访问日志格式。页面禁止缓存并清理地址栏，不引入外部脚本或字体。

本机已通过插件 31 项测试、Django 桥接 7 项测试，以及现有站点 62 项回归测试；浏览器检查了手机/桌面布局、失败重试、复制和 URL 清理。WG 在测试中被模拟，部署后需用本人账号实际授权验证。
