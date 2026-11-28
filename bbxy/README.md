# BBXY 自动签到

使用 GitHub Actions 每天自动登录并完成 BBXY 签到。

## 配置 GitHub Secrets

进入仓库：

`Settings` → `Secrets and variables` → `Actions` → `New repository secret`

添加以下两个 Repository secrets：

| Secret | 说明 |
| --- | --- |
| `BBXY_EMAIL` | BBXY 登录邮箱/用户名 |
| `BBXY_PASSWORD` | BBXY 登录密码 |

账号密码不会写入代码或 Workflow 日志。

## 自动执行时间

Workflow 默认每天执行一次：

- UTC：01:05
- 中国标准时间（UTC+8）：09:05

GitHub Actions 的定时任务可能存在少量延迟。

## 手动测试

配置 Secrets 后，可以进入：

`Actions` → `BBXY Daily Check-in` → `Run workflow`

手动触发一次签到，检查运行日志确认是否成功。

## 当前接口

脚本使用 BBXY 当前前端对应的 API：

- 登录：`POST /api/v1/bbxy/passport/login`
- 签到：`POST /api/v1/bbxy/checkin`
- 登录成功后使用返回的 `auth_data` 作为 `Authorization` 请求头完成签到。

`auth_data` 不会输出到 Workflow 日志，也不会保存到仓库。

## 文件说明

- `checkin.py`：每次运行时重新登录，获取临时认证信息并签到。
- `.github/workflows/bbxy-checkin.yml`：每日定时签到 Workflow。

脚本不依赖浏览器抓包中的 `cf_clearance`、`PHPSESSID`、`uid`、`key` 等旧 Cookie。
