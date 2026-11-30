# 小程序技术栈选型与复用体量评估

## 选型决策表

| 方案 | 适用前提 | 代价 |
|---|---|---|
| 原生小程序 + TypeScript | 小程序是唯一/主要交付渠道 | 无框架层，包体最小，调试直达开发者工具；纯逻辑需抽成共享模块 |
| Taro（React/Vue 语法） | 同一套代码要同时长期交付 H5 和小程序 | 多一层 runtime（包体 +100~200KB），DOM 组件全部改 `View/Text/Image`，`px`→`rpx` 需逐屏核对，能力封装常比原生晚一版 |
| uni-app | 团队是 Vue 栈 | 现有 React 代码零复用 |
| web-view 套壳 | 无 | 审核会拒；摄像头/录音等能力受限；不可作为省事方案 |

**判定规则**：H5 只是验证渠道 → 选原生，跨端框架的红利消失；H5 与小程序长期并行 → Taro 一套码最省。

## 复用体量评估（给建议前必做）
不要凭“我们用的是 React18 + Vite + TS”就断言 UI 层可复用，先跑三条命令拿到事实：

```bash
find src -type f | wc -l                       # 文件数
wc -l $(find src -name '*.ts*') | tail -1      # 逻辑体量
python3 -c "import json;d=json.load(open('package.json'));print(list(d.get('dependencies',{})))"
```

判读：
- 依赖只有 `react` / `react-dom` → 没有组件库和路由，能搬的只有纯 TS 逻辑（API 客户端、上传、类型定义），UI 基本全重写。
- 依赖里有 Radix/shadcn/antd 这类 DOM 组件库 → 跨端框架下不可用，重写量按页面数估。
- 行数在数千行量级时，跨端框架的“复用红利”主要落在逻辑层，不足以单独支撑选型。

## 小程序能力映射要点
- 相机/相册：`wx.chooseMedia`（替代 `<input type=file>`）；上传用 `wx.uploadFile`，需在后台配置 uploadFile 合法域名。
- 音频播放：`wx.createInnerAudioContext`，注意 `obeyMuteSwitch`、后台播放限制。
- 路由：`wx.navigateTo` / `switchTab`，页面栈上限 10 层。
- 包体：主包 2MB、总包 20MB 量级限制，超出必须分包；Taro runtime 计入主包。
- 登录：`wx.login` 换 code → 后端换 openid，静默登录不需要手机号授权。
