# 战舰世界·随机战舰

战舰世界的随机抽船工具，解决你不知道开什么的困扰。支持联网获取账号公开船池，以及登录验证获得完整详细船池。

**一个仓库维护两部分，两个独立发行版分别安装。**

| 需要什么 | 下载与使用 |
| --- | --- |
| 机器人抽船和账号管理 | [插件发行版 `plugin-v1.0.0`](https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/plugin-v1.0.0) |
| 浏览器授权成功后自动更新港口 | [Django 后端发行版 `backend-v1.0.0`](https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/backend-v1.0.0) |

不要把 Django 后端压缩包安装到 AstrBot。GitHub 自动生成的 **Source code** 是整个仓库；请优先下载发行版中明确命名的组件 ZIP。

## 1. 安装插件

要求：AstrBot **>=3.4.0,<5**（兼容 v3.4 / v3.5 与 v4.x，已于 4.29.4 实测验证）、Python **>=3.10**。

在 AstrBot 插件管理中通过仓库地址安装：

```text
https://github.com/dhc316/astrbot_plugin_wows_randomship
```

或下载 `astrbot_plugin_wows_randomship-v1.0.0.zip`，使用本地插件安装。依赖由 `requirements.txt` 提供。抽船、状态、帮助和账号操作默认输出图片；图片渲染或发送失败时自动转文字。随包提供中文字体，无需联网下载；登录网址保持可点击的文字。可在插件数据目录放置 `font.ttf` 覆盖字体。

仓库根目录就是插件入口。插件内部名称和数据目录保留为 **`astrbot_plugin_wows_random_ship`**，这是为了继续读取已有账号数据，不必为了仓库改名迁移账号文件。

本次按项目要求将版本重新从 **1.0.0** 开始。已安装旧 v3/v4 的用户请先备份插件数据，再手动安装本次插件 ZIP；版本比较可能不会主动提示更新。Django 仍需配套使用本次 1.0.0 回跳组件。

## 2. 怎么使用

```text
/随机战舰 绑定 亚服 你的昵称
/随机战舰                         # 默认使用非空个人船池，否则使用全池
/随机战舰 我的 10 驱逐舰
/随机战舰 全部 8-11 美 日 战列舰
/随机战舰 更新港口                 # 拉取个人公开船池
/随机战舰 登录                     # 每次均可重新授权完整港口
/随机战舰 状态
/随机战舰 列表 我的 10
/随机战舰 解绑
/随机战舰 更新                     # 只更新公共全船池资料
/随机战舰 帮助
/wwshelp
```

等级、舰种、国家各组内部取并集，组与组之间取交集，顺序任意。保留原有中文、英文和简称别名，详见[插件使用说明](docs/PLUGIN.md)。

**个人船池的更新流程：**

```text
绑定 → 公开船池 → 登录授权 → 完整港口
                        ↓
以后可直接再次登录，或先“更新港口”再重新登录验证
```

- 公开船池来自公开出战记录，可能包含已出售的船，也可能缺少从未出战的船。
- 完整港口是本次授权时的快照，不是实时持续同步。
- `/随机战舰 更新港口` 会将本次快照切为公开船池；要完整港口，再发送“登录”。
- 查询或保存失败会保留之前可用的快照。已验证账号不会被禁止再次登录。

## 3. 配置 Django 自动回跳

后端是加入已有 Django **5.2** 站点的回跳组件，不是一个需要替换现有网站的完整 Django 项目。

1. 下载独立的 Django 后端 ZIP，将其中的 `wows_callback_bridge.py`、`templates/`、`static/` 合并到现有 Django 项目。
2. 按 [Django 使用说明](django_backend/README.md) 注册回跳路由。
3. 在站点 `settings.py` 配置 Django 能访问的插件地址：

   ```python
   WOWS_PLUGIN_CALLBACK = "http://127.0.0.1:6187/wows/callback"
   ```

   如果分容器部署，请改为实际的插件服务名或可达地址。

4. 在插件面板配置：

   ```json
   {
     "callback_enabled": true,
     "callback_port": 6187,
     "callback_path": "/wows/callback",
     "callback_public_base": "https://你的Django域名"
   }
   ```

   **`callback_public_base` 是浏览器访问的 Django 地址；`WOWS_PLUGIN_CALLBACK` 是 Django 访问的内部插件地址，两者用途不同。**

5. 重载插件与 Django，按站点方式发布静态文件；使用 `collectstatic` 的部署需重新收集静态文件。

用户发送“登录”后，在 WG 页面授权，Django 页面会显示处理中、成功结果或失败重试。新链接携带 15 分钟有效的一次性 state，回调检查绑定账号，完成后不保存 WG 访问令牌。

自动转接失败时，网页可复制私聊验证指令；也可私聊机器人发送 `/随机战舰 验证 <授权回调网址>`。验证凭证不要发到群中。

### 图片与网页预览

抽船卡片使用平面海图纹理、独立等级标识及船池信息；下图为演示数据：

![抽船结果卡片](docs/screenshots/result-card.png)

[帮助卡片](docs/screenshots/help-card.png) · [账号状态卡片](docs/screenshots/status-card.png)

图片与发送失败均有完整文字降级；`result_style=text` 可始终使用文字。

### 网页预览

下图使用演示数据：

![Django 授权结果页面](docs/screenshots/callback-desktop.png)

[手机布局预览](docs/screenshots/callback-mobile.png)

## 4. 仓库与发行版结构

```text
main.py / metadata.yaml / wows/     AstrBot 插件
ships/                             全船池初始资料
tests/                             插件行为测试
django_backend/                    Django 回跳后端、模板、Logo 和集成测试
docs/                              使用说明、预览与发行说明
scripts/package_release.py         两组件分别打包
.github/workflows/                 测试与分组件发行
```

| 组件 | 版本声明 | Git 标签 | 发行包 |
| --- | --- | --- | --- |
| 插件 | `metadata.yaml` | `plugin-v1.0.0` | `astrbot_plugin_wows_randomship-v1.0.0.zip` |
| Django 后端 | `django_backend/VERSION` | `backend-v1.0.0` | `django_wows_callback-v1.0.0.zip` |

两个发行版各自只附本组件 ZIP 和 SHA256 文件。插件发行版设为 GitHub Latest，避免后台包被误当作插件更新包。

## 5. 开发、测试与发布

安装开发依赖：

```shell
python -m pip install -r requirements-dev.txt
```

运行插件测试前，将 `ASTRBOT_ROOT` 指向独立测试目录。PowerShell 示例：

```powershell
$env:ASTRBOT_ROOT = Join-Path $env:LOCALAPPDATA 'AstrBotTests/wows'
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s django_backend -p test_wows_callback.py -v
```

仓库包含 **31 项插件测试及 7 项 Django 桥接测试**，使用模拟 WG 和真实本机 HTTP 转接。原 Django 站点另外执行过 62 项回归测试；这些站点业务测试不属于本仓库。真实 WG 授权与 QQ 收发需要部署后使用本人账号确认。

分别打包：

```shell
python scripts/package_release.py --component plugin --version 1.0.0
python scripts/package_release.py --component backend --version 1.0.0
```

推送 `plugin-v*` 或 `backend-v*` 标签会分别生成对应 GitHub Release；两部分可独立升级版本。

原账号文件、运行数据、站点密钥和环境配置不属于仓库内容。升级前请备份 `data/plugin_data/astrbot_plugin_wows_random_ship/`。

Logo 使用内置 ImageGen 制作；[生成与编辑提示词](logo_prompt.txt)。许可见 [LICENSE](LICENSE)。

随插件分发的 Noto Sans SC 字体使用 SIL OFL 1.1，来源和许可见 [字体说明](assets/fonts/README.md)。
