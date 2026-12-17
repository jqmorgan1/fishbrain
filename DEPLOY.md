# 钓鱼脑 · 一键上云指南

后端只用 Python 标准库，已经打包好 `Dockerfile` 和 `docker-compose.yml`，支持下面两条最稳的上云路线：

---

## 方案 A：微信云托管（最省事，推荐个人开发者）
**优点**：免买独立服务器、免自己配 HTTPS 证书、免折腾域名备案，微信生态原生支持，按量计费有免费额度。

1. 在微信公众平台注册一个个人小程序（免费），拿到 **AppID** 和 **AppSecret**。
2. 打开微信开发者工具 → 点顶部 **「云托管」** → 开通服务。
3. 新建服务（如 `fishbrain`）：
   - 上传代码目录选本项目里的 `server/`（里面已经放好了 [Dockerfile](file:///C:/Users/jqmor/.gemini/antigravity/scratch/fishbrain/server/Dockerfile)）
   - 监听端口填 `8787`，健康检查路径填 `/health`
   - 环境变量填入 `WX_APPID` 和 `WX_SECRET`
   - 挂载一个持久化云存储卷到 `/data`（用于永久保存 `fishbrain.db` 和上传照片）
4. 部署完成后，云托管会给你一个 `https://xxx.sh.run.tcloudbase.com` 域名：
   - 打开 `miniprogram/utils/api.js`
   - 把 `BASE` 改成这个 `https://...` 地址
   - 把 `USE_WX_LOGIN` 改成 `true`
5. 在微信开发者工具点 **「上传」** → 到微信公众平台提交审核即可正式发布！

---

## 方案 B：腾讯云 / 阿里云轻量服务器（完全自主可控）
**适用**：你有一台 Linux 云服务器 + 已 ICP 备案的域名（如 `api.你的域名.com`）。

1. 把整个 `fishbrain/` 传到服务器，把 `deploy/Caddyfile` 里的 `api.example.com` 改成你的域名。
2. 在服务器执行一条命令启动（自动签发免费 HTTPS 证书 + 数据持久化在 `deploy/data`）：
```bash
cd fishbrain/deploy
WX_APPID="你的AppID" WX_SECRET="你的AppSecret" docker compose up -d --build
```
3. 在微信公众平台 → 开发设置 → 服务器域名中，把 `https://api.你的域名.com` 加入 **request 合法域名** 和 **downloadFile 合法域名**。
4. 修改 `miniprogram/utils/api.js`：
   - `BASE = 'https://api.你的域名.com'`
   - `USE_WX_LOGIN = true`
5. 开发者工具点 **「上传」** → 提交审核发布。

---

## 本地日常使用小提示
- 只要在本机调试，`USE_WX_LOGIN` 保持 `false` 即可，完全不影响本地开发。
- 所有业务数据都在 `fishbrain.db` 单文件 + `uploads/` 图片目录里，随时拷贝一份就是完整备份。
