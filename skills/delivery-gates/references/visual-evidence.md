# 视觉证据：用真后端截页面并提交

验收项含「两端截图对照」「页面 × 区块截图」这类 CI 产不出的证据时，父进程自己造。全流程都是命令行，不需要实现者参与。

## 1. 起真后端

```bash
cd <worktree>/backend
set -a && . /path/to/sibling/backend/.env && set +a
export ATG_CONTENT_DIR=content/demo ATG_DEMO_MODE=1
exec .venv/bin/python -m uvicorn app.main:app --port 8010 --host 127.0.0.1
```

- 开关类变量一定 `export` 后再 `exec`。`VAR=x cmd1 && cmd2` 只作用于 `cmd1`；`.env` 里的同名变量在 sourcing 时又会覆盖前面的赋值。
- **起服务后先在进程内自检配置，再发探针**：`.venv/bin/python -c "from app.config import settings; print(settings.atg_demo_mode, settings.atg_content_dir)"`。
- 匿名面探针：`curl -s "127.0.0.1:8010/exhibit?q=<真实词>" | jq '.items|length'`。返 401 是开关没进进程，回头修启动命令，不要去改前端或放宽鉴权。

## 2. 造登录态与数据

```bash
python -m scripts.user_admin add --username shot --display-name "截图临时" --password <pw>
TOKEN=$(curl -s -X POST 127.0.0.1:8010/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"shot","password":"<pw>"}' | jq -r .token)
curl -s -o /dev/null -w '%{http_code}\n' -X POST 127.0.0.1:8010/me/history \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '<真实 body>'
```

- 列表页截图前灌 2–3 条真实记录，否则截出来是空态，reviewer 无从判断行渲染。空态若也是验收项，另截一张并标明。
- token 存 `/tmp/<name>_token.json`，收尾删。

## 3. 前端用构建产物

```bash
export PATH="$HOME/.nvm/versions/node/<ver>/bin:$PATH"
npm run build   # dist 由后端 /static 挂载；入口 <base>/static/dist/index.html#/<route>
```

dev server 的 DOM 与产物不同源（代理、base 路径、代码分割），截图不能作为契约证据。

## 4. 注入登录态

- localStorage 键从 `src/auth.ts` 读（常见 `atg_token` / `atg_user`），别猜。
- 顺序：`new_tab(url)` → `wait_for_load()` → `localStorage.setItem(...)` → `goto_url(...#/route)`。导航前写入会被新 tab 的初始上下文吃掉，症状是页面永远停在登录态。

## 5. 视口与全页截图

```python
cdp('Emulation.setDeviceMetricsOverride',
    width=390, height=844, deviceScaleFactor=1, mobile=True)
shot = cdp('Page.captureScreenshot', format='png', captureBeyondViewport=True)
```

- override 必须在 tab 已存在之后调用：`new_tab` 会重置它，症状是 `innerWidth` 仍是 1280。设置后可读 `js('window.innerWidth')` 复核。
- **`deviceScaleFactor=1`**：DPR 2 的全页图宽 780 px，左半有内容、右半留白时会被 reviewer 读成「并排两块重复」，白烧一轮解释。

## 6. 落盘前自查

```python
import base64, struct
raw = base64.b64decode(shot['data'])
w, h = struct.unpack('>II', raw[16:24])   # PNG IHDR
assert w == 390, (w, h)
open(path, 'wb').write(raw)
```

再抽一张 `image_info` 核：主题一致、无破图、无模板变量泄漏、关键文案在屏、无纵向重叠。

## 7. 交给实现方提交

截图文件由实现 session 的提交带上（`docs(...): attach ... screenshots`），父进程只产出文件。对照表/PR 正文补：后端与数据集、灌入数据、视口、DPR、每张图对应路由，以及仍然缺的那一侧（如小程序真机走查）。

## 8. 收尾

```bash
python -m scripts.user_admin disable --username shot
rm -f /tmp/<name>_token.json
pgrep -af "[u]vicorn app.main" && pkill -f "[u]vicorn app.main"
```

不用普通模式 `pkill -f "uvicorn app.main:app"`：它匹配到你这条 shell 的命令行，把自己 SIGTERM 掉，返回 exit -15，看起来像服务拒绝退出。
