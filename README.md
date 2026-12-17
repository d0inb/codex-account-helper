# Codex 账号管家

一个运行在 Windows 本机的账号整理工具。按空间管理自己有权使用的账号，查找备注和授权状态，为每个账号保留独立的浏览器资料目录。管理页和可选的桌面托盘程序共用同一个 Python 后端。

> [!WARNING]
> **密码和 TOTP 密钥会一起以明文写入本机。** 移除账号也会生成包含凭据的明文备份，并保留浏览器 Cookie。请只在受信任、访问受限的个人设备上使用，避免共享目录和云同步。建议先用虚构数据试用。详见 [数据与隐私](SECURITY.md)。

![账号管家按空间分组的界面，图中全部为 example.com 示例邮箱](docs/preview.png)

## 启动管理页

1. 安装 [Python 3.10 或更高版本](https://www.python.org/downloads/windows/)，用普通用户权限将源码放入可写目录。后端仅用 Python 标准库。
2. 双击 `一键启动.bat`，或在项目根目录运行下列命令。首次启动会建立空账号库，并用默认浏览器打开管理页。

   ```powershell
   python helper.py --launch
   ```

3. 在管理页按 **Ctrl + K** 查找邮箱、编号、空间或备注。打开账号详情，将备注写成「7号空间所有者」或「7号空间成员」并保存，即可按空间归组。已失效的账号会单独显示。
4. 用完后双击 `停止服务.bat` 或运行 `python helper.py --stop`。仅关闭管理页标签不会停止本机服务。

管理服务默认监听 `127.0.0.1:18766`。端口冲突时，可在停止服务后修改自动创建的 `settings.json` 中的 `port`。请通过启动脚本打开管理页，直接访问端口不会获得管理权限。

## 功能与条件

| 功能 | 使用条件 |
| --- | --- |
| 账号整理、备注、搜索、按需查看验证码 | 本机管理服务，系统时钟准确 |
| 专属窗口、Cockpit 授权 | Windows 上的 Edge 或 Chrome，以及监听 `127.0.0.1:65532` 的可信 HTTP 代理。界面中称为 Nano，项目不附带代理或 Cockpit |
| 登录页辅助填写 | 浏览器允许加载本地扩展。只在核对过的官方登录页上点击操作，最后由本人确认 |
| 独立桌面窗口与托盘 | Windows x64、.NET Framework 4.8、[WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) 及下方的构建步骤 |

「批量导入」支持每行一个账号，三列依次为邮箱、密码和 TOTP 密钥。可用 CSV 或制表符分隔。格式错误时整批不写入，已存在的邮箱会跳过。分组和状态由使用者维护，打开授权窗口不会自动改变状态。

专属窗口会保留登录状态。浏览器未自动加载扩展时，在相应账号的「插件设置」中查看生成的专属目录。仓库里的 `extension/` 只提供模板。切勿分享实际绑定目录。浏览器策略禁用本地扩展时，可继续用管理页整理账号。

## 可选桌面版

在 **Windows PowerShell** 中从项目根目录执行以下命令。构建脚本从 NuGet 获取固定版本的 WebView2 SDK，核对 SHA-256，然后使用系统 .NET Framework 编译器生成桌面程序。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-desktop.ps1
.\desktop\CodexAccountHelper.exe
```

已有原版 SDK 包时，可为构建脚本传入 `-SdkPackage .\Microsoft.Web.WebView2.1.0.4370.26.nupkg`。请保留根目录的 Python、前端和扩展源码，以及 `desktop/` 下生成的依赖文件。关闭窗口会收进系统托盘，右键托盘图标可彻底退出。

## 开发和测试

```powershell
python -m unittest discover -s tests -v
```

测试使用临时目录、虚构账号和公开的 RFC 6238 测试向量，覆盖空库初始化、导入、分组所需的备注与状态、验证码、移除备份、扩展绑定和本机 API 权限。测试无需登录在线账号。

| 位置 | 内容 |
| --- | --- |
| `helper.py` | 本机 HTTP 服务、账号存储和浏览器启动 |
| `web/` | 本机管理页面 |
| `extension/` | 浏览器扩展模板 |
| `desktop/src/` | Windows Forms 与 WebView2 桌面窗口 |
| `tests/` | Python 标准库测试 |

## 许可

原创源码使用 [MIT 许可证](LICENSE)。构建时获取的 Microsoft WebView2 SDK 遵循其随附条款，脚本会将对应的 `LICENSE.txt` 和 `NOTICE.txt` 保存到 `desktop/`。

这是独立的社区项目，与 OpenAI 没有隶属关系。仅用于管理本人拥有或已获授权的账号。
