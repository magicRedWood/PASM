# 已废弃（Deprecated）

本目录的 MLIR dialect 风格 Python 实现已**逐步废弃**，由 `go/` 目录的 Go 工具链（`cc` + `emulator`）取代。

- 新语言模型（TB/MB 时空重构）：见 `notes/note3.md`、`notes/note4.md`。
- 新工具链：`go/cmd/cc`（检查 + 链接）、`go/cmd/emulator`（仿真）。
- 本目录保留仅供历史对照，**不再新增特性**；后续将移除。
