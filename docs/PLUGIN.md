# 战舰世界·随机战舰 v1.0.0

战舰世界的随机抽船工具，解决你不知道开什么的困扰。支持联网获取账号公开船池，以及登录验证获得完整详细船池。

兼容 AstrBot `>=3.4.0,<5`（v3.4/v3.5 与 v4.x，Python `>=3.10`）。抽船只读本地快照；公开船池刷新、WG 完整港口授权和 Django 回跳分开处理。

## 指令

| 指令 | 行为 |
| --- | --- |
| `/随机战舰` | 有非空个人快照时使用个人船池，否则使用全船池 |
| `/随机战舰 8-11 美 日 驱逐舰` | 等级、国家、舰种组内并集，跨组交集 |
| `/随机战舰 我的 10` | 强制个人船池，不自动退回全池 |
| `/随机战舰 全部 10 战列舰` | 强制使用全船池 |
| `/随机战舰 绑定 亚服 昵称` | 查询账号，获取公开船池；成功保存后替换绑定 |
| `/随机战舰 更新港口` | 重新获取个人公开船池，清除旧授权状态，可再次登录 |
| `/随机战舰 登录` | 每次生成新的一次性授权链接，已经验证也能重新登录 |
| `/随机战舰 验证 <网址或令牌>` | 私聊手动验证；支持旧站点只读记录导入 |
| `/随机战舰 状态` | 查看账号、快照来源、数量及更新时间 |
| `/随机战舰 解绑` | 删除个人绑定、快照和待处理登录 |
| `/随机战舰 列表 我的 10` | 显示匹配船名，最多 100 艘 |
| `/随机战舰 更新` | 仅更新全船池资料，不更新个人港口 |
| `/随机战舰 帮助` | 本地帮助卡片 |
| `/wwshelp` | 战舰世界系列工具指令总览 |

原有中英文别名保留。新增 `刷新港口`、`更新我的`、`refresh_port` 与 `更新港口` 等价。等级支持 1～11、中文/罗马数字、`t10`、`10级`及区间。无效条件和冲突来源会明确提示。

**公开船池是历史出战记录，可能包含已出售的船，也可能缺少从未出战的船。完整港口是成功授权时的当前港口快照，并非持续实时同步。**

典型流程：绑定 → 公开船池 → 登录授权 → 完整港口。以后可以直接再次登录，也可以先“更新港口”拉公开船池，再重新验证。任何查询或写盘失败均保留之前可用的快照。

## Django 网页回跳部署

浏览器链路：

```text
/随机战舰 登录
  → WG 授权页面
  → Django /wows/callback/<用户>/<state>/
  → 网页 POST 到 Django 的 complete/ 路由
  → Django POST 到插件 /wows/callback/complete
  → 校验 state 和绑定账号 → 获取港口 → 保存成功 → 网页显示结果
```

需要配套部署本仓库 `django_backend/` 中的回跳组件，详见 [Django 使用说明](https://github.com/dhc316/astrbot_plugin_wows_randomship/tree/main/django_backend)：

- `wows_callback_bridge.py`
- 将 `django_backend/README.md` 中的回跳路由合并到站点 `urls.py`
- `templates/wows/callback.html`
- `static/wows/logo.png`

插件配置：

```json
{
  "callback_enabled": true,
  "callback_host": "0.0.0.0",
  "callback_port": 6187,
  "callback_path": "/wows/callback",
  "callback_public_base": "https://你的Django域名"
}
```

`callback_public_base` 填 Django 站点的外部地址，包含实际使用的端口；不要填插件回调端口。Django 后端需要能访问插件监听地址。在 Django `settings.py` 中按部署位置设置：

```python
WOWS_PLUGIN_CALLBACK = "http://127.0.0.1:6187/wows/callback"
# Docker 分开部署时，改为 Django 容器可访问的插件服务名或实际地址。
```

新链接包含一次性 state，15 分钟有效。再次发送“登录”会替换之前的待验证链接；成功后的同一回跳可短时重试，不重复拉取数据。旧的无 state 网页链接会提示重新登录。

页面提供处理中、成功、失败、重试和私聊验证指令复制；会从地址栏移除授权 query，响应禁止缓存，不加载外部字体或分析脚本。自动转接失败时，可以在私聊提交原回调网址。新流程无需 Django 保存 WG 令牌，插件在获取完整快照后也不保留访问令牌。

旧站点的 `/wows/api/*` 保留既有行为，新版机器人不依赖这些旧接口。旧 `wows_data.json` 仅在明确配置 `site_data_path` 后用于手动导入，不作为新流程的数据源。

## 数据与升级

本次版本重新从 1.0.0 开始。旧 v3/v4 用户请备份数据后手动安装本次 ZIP；自动版本检查可能不会将 1.0.0 识别为更高版本。Django 回跳组件请使用配套的 1.0.0 发行版。

数据仍在 `data/plugin_data/astrbot_plugin_wows_random_ship/`。原 `accounts.json` 可直接读取，历史国家代码在内存中规范化；坏文件会报错并保留，不以空数据覆盖。只有首次执行写操作时才提交新版结构。

全船池优先读现有 `pool/ships_clean.json`，没有时用随插件提供的 `ships/ships.json` 初始化。卡片文件采用唯一 ID；保留最近 64 张及最近 10 分钟内文件，避免删除尚在发送的图片。高峰期间数量可暂时超过 64。

抽船、帮助、账号状态、绑定、港口刷新、验证、解绑、列表和全船池更新结果默认发送本地图片。图片渲染或平台发送失败时自动发送完整文字；登录网址和错误提示使用文字。可用 `result_style=text` 始终输出文字。

插件自带 Noto Sans SC 中文字体（SIL OFL 1.1），Linux 和 Docker 无需另行安装字体。可将中文字体放到插件数据目录的 `font.ttf` 覆盖。

## 开发与验证

插件测试在 AstrBot 根目录执行，先将 `ASTRBOT_ROOT` 设为独立测试目录：

```powershell
$env:ASTRBOT_ROOT = Join-Path $env:LOCALAPPDATA 'AstrBotTests/wows'
.\.venv\Scripts\python.exe -B -m unittest discover -s .\data\plugins\astrbot_plugin_wows_random_ship\tests -v
```

在仓库根目录执行 Django 桥接测试：

```powershell
python -B -m unittest discover -s django_backend -p test_wows_callback.py -v
```

测试使用模拟 WG，不读取真实账号、不请求真实港口。涵盖重复登录、公开池刷新、一次性 state、错账号、并发、磁盘失败、旧数据迁移、图片降级及 Django→插件真实本机 HTTP 转接。真实 WG 授权及 QQ 收发仍需部署后用本人账号检查。

Logo 由内置 ImageGen 生成并按用户要求改为平面图标和深青蓝背景；完整编辑提示词见 [logo_prompt.txt](https://github.com/dhc316/astrbot_plugin_wows_randomship/blob/main/logo_prompt.txt)。
