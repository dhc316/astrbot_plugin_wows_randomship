# 战舰世界·随机战舰 (`astrbot_plugin_wows_randomship`)

![AstrBot](https://img.shields.io/badge/AstrBot-%3E%3D3.4.0%2C%3C5-2563eb)
![Python](https://img.shields.io/badge/Python-%3E%3D3.10-0ba99b)
![License](https://img.shields.io/badge/License-MIT-64748b)

战舰世界的随机抽船工具，解决你不知道下一把开什么的困扰。支持全船池抽取、联网获取账号公开船池、Wargaming 官方登录获取完整港口（含网页端一键登录直推同步），并以高清战舰立绘卡片输出结果。

**一个仓库维护两部分，两个独立发行版分别安装。**

| 需要什么 | 下载与使用 |
| --- | --- |
| 机器人抽船和账号管理 | [插件发行版 `plugin-v1.0.0`](https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/plugin-v1.0.0) |
| 浏览器授权成功后自动更新港口 | [Django 后端发行版 `backend-v1.0.0`](https://github.com/dhc316/astrbot_plugin_wows_randomship/releases/tag/backend-v1.0.0) |

不要把 Django 后端压缩包安装到 AstrBot。GitHub 自动生成的 **Source code** 是整个仓库；请优先通过仓库地址安装或在发行版中下载明确命名的组件 ZIP。

---

## 近期更新亮点

- **官方高清战舰立绘 + 矢量剪影回退**：抽船结果卡片自动拉取并本地缓存 WG 官方战舰侧视图，配合海图聚光底纹展示；离线或无立绘时自动绘制对应舰种矢量剪影。
- **加值 / 特种战舰纯金色船名**：自动识别加值船（`is_premium`）与十级/特种战舰（`is_special`），在卡片上以金色字体清晰区分。
- **网页登录自动同步机器人**：回调服务新增 `POST /wows/callback/web-sync`（支持 `web_sync_token` Bearer 鉴权），在网页端完成一次 WG 登录后可直接把完整港口同步至 QQ 机器人，无需重复登录。
- **稳定性与老版本全面兼容**：新增 WG `407 REQUEST_LIMIT_EXCEEDED` / `429` / `5xx` 指数退避重试、自动跳过百科中已下架的 `null` 活动/租借船，并向下兼容 **AstrBot `>=3.4.0,<5`**（v3.4 / v3.5 / v4.x）与 **Python `>=3.10`**。

---

## 效果预览

### 1. 抽船结果卡片（常规银币船 & 加值/特种金船官方立绘）

| 常规战舰示例（得梅因） | 加值 / 特种战舰示例（猫鲨 · 金色船名） |
| :---: | :---: |
| ![常规抽船卡片](docs/screenshots/result-card.png) | ![加值特种抽船卡片](docs/screenshots/result-card-gold.png) |

### 2. 帮助卡片与账号状态卡片

| 指令帮助卡（`/随机战舰 帮助`） | 账号状态卡（`/随机战舰 状态`） |
| :---: | :---: |
| ![帮助卡片](docs/screenshots/help-card.png) | ![账号状态卡片](docs/screenshots/status-card.png) |

### 3. Django 授权回跳网页预览

![Django 授权结果页面](docs/screenshots/callback-desktop.png)

[查看手机端布局预览](docs/screenshots/callback-mobile.png) · 图片渲染或发送失败时自动降级为完整文字，`result_style=text` 可始终使用纯文字输出。

---

## 1. 安装插件

要求：AstrBot **`>=3.4.0,<5`**（兼容 v3.4 / v3.5 与 v4.x，已于 4.29.4 实测验证）、Python **`>=3.10`**。

在 AstrBot 插件管理中通过仓库地址安装：

```text
https://github.com/dhc316/astrbot_plugin_wows_randomship
```

或下载 `astrbot_plugin_wows_randomship-v1.0.0.zip` 本地安装。依赖由 `requirements.txt` 提供。随包内置开源思源黑体（无需联网下载，容器内零乱码），也可在插件数据目录放置 `font.ttf` 覆盖字体；登录网址始终保持可点击文字。

仓库根目录就是插件入口。插件内部名称和数据目录保留为 **`astrbot_plugin_wows_random_ship`**，方便旧版本用户直接沿用已有账号数据。

---

## 2. 怎么使用

```text
/随机战舰 绑定 亚服 你的昵称
/随机战舰                         # 默认使用非空个人船池，否则使用全船池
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

等级、舰种、国家各组内部取并集，组与组之间取交集，顺序任意。保留原有中文、英文和简称别名，详见 [插件使用说明](docs/PLUGIN.md)。

**个人船池的更新流程：**

```text
绑定 → 公开船池 → 登录授权 / 网页登录同步 → 完整港口
                              ↓
      以后可直接再次登录，或先“更新港口”再重新登录验证
```

- 公开船池来自公开出战记录，可能包含已出售的船，也可能缺少从未出战的船。
- 完整港口是本次授权时的快照，不是实时持续同步。
- `/随机战舰 更新港口` 会将本次快照切为公开船池；要完整港口，再发送“登录”或从配套网页登录同步。
- 查询或保存失败会保留之前可用的快照；已验证账号不会被禁止再次登录。

---

## 3. 配置 Django 自动回跳与网页同步

后端是加入已有 Django 站点的回跳组件，不是一个需要替换现有网站的完整 Django 项目。

1. 下载独立的 Django 后端 ZIP，将其中的 `wows_callback_bridge.py`、`templates/`、`static/` 合并到现有 Django 项目。
2. 按 [Django 使用说明](django_backend/README.md) 注册回跳路由。
3. 在站点 `settings.py` 配置 Django 能访问的插件地址（及可选的网页同步共享密钥）：

   ```python
   WOWS_PLUGIN_CALLBACK = "http://127.0.0.1:6187/wows/callback"
   WOWS_WEB_SYNC_TOKEN = "your-shared-secret-token"  # 可选，与插件配置 web_sync_token 一致
   ```

   如果分容器部署，请改为实际的插件服务名或可达地址。

4. 在插件面板配置：

   ```json
   {
     "application_id": "建议填写自己在 developers.wargaming.net 申请的 ID",
     "callback_enabled": true,
     "callback_port": 6187,
     "callback_path": "/wows/callback",
     "callback_public_base": "https://你的Django域名",
     "web_sync_token": "your-shared-secret-token"
   }
   ```

   **`callback_public_base` 是浏览器访问的 Django 地址；`WOWS_PLUGIN_CALLBACK` 是 Django 访问的内部插件地址，两者用途不同。**

5. 重载插件与 Django，按站点方式发布静态文件；使用 `collectstatic` 的部署需重新收集静态文件。

用户发送“登录”后，在 WG 页面授权，Django 页面会显示处理中、成功结果或失败重试。新链接携带 15 分钟有效的一次性 state，回调检查绑定账号，完成后不保存 WG 访问令牌。自动转接失败时，可私聊机器人发送 `/随机战舰 验证 <授权回调网址>`（请勿在群中发送凭证）。

---

## 4. 仓库与发行版结构

```text
main.py / metadata.yaml / wows/     AstrBot 插件
assets/fonts/                       内置思源黑体（SIL OFL 1.1）
ships/                              全船池初始资料
tests/                              插件行为测试
django_backend/                     Django 回跳后端、模板、Logo 和集成测试
docs/                               使用说明、预览截图与发行说明
scripts/package_release.py          两组件分别打包
.github/workflows/                  测试与分组件发行
```

| 组件 | 版本声明 | Git 标签 | 发行包 |
| --- | --- | --- | --- |
| 插件 | `metadata.yaml` | `plugin-v1.0.0` | `astrbot_plugin_wows_randomship-v1.0.0.zip` |
| Django 后端 | `django_backend/VERSION` | `backend-v1.0.0` | `django_wows_callback-v1.0.0.zip` |

两个发行版各自只附本组件 ZIP 和 SHA256 文件。插件发行版设为 GitHub Latest，避免后台包被误当作插件更新包。

---

## 5. 开发、测试与发布

```powershell
$env:ASTRBOT_ROOT = Join-Path $env:LOCALAPPDATA 'AstrBotTests/wows'
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s django_backend -p test_wows_callback.py -v
```

仓库包含 **40 项插件测试及 7 项 Django 桥接测试**，覆盖抽船筛选、立绘缓存与剪影回退、金色船名渲染、网页 Bearer 同步、WG 407 重试与并发账号存储。

分别打包：

```shell
python scripts/package_release.py --component plugin --version 1.0.0
python scripts/package_release.py --component backend --version 1.0.0
```

原账号文件、运行数据、站点密钥和环境配置不属于仓库内容。升级前请备份 `data/plugin_data/astrbot_plugin_wows_random_ship/`。

Logo 使用内置 ImageGen 制作；[生成与编辑提示词](logo_prompt.txt)。许可见 [LICENSE](LICENSE)。随插件分发的 Noto Sans SC 字体采用 SIL OFL 1.1，来源和许可见 [字体说明](assets/fonts/README.md)。
