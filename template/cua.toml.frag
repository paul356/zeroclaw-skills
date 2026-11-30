# 桌面操作（截屏/点击）走外部 cua-driver；打包时若机器上没有就整段不生成。
[[mcp.servers]]
name = "cua"
transport = "stdio"
command = "{{CUA_BIN}}"
args = ["mcp"]
tool_timeout_secs = 120

[mcp.servers.env]
DISPLAY = "{{CUA_DISPLAY}}"
XAUTHORITY = "{{CUA_XAUTHORITY}}"