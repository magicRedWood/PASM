# PASM —— 并行汇编语言

一种定制的并行汇编语言（Parallel ASseMbly），用作中间层 / 目标层语言，
便于进一步编译、优化，或实现为真实机器汇编、LLM 后端、WASM 等目标。

## 目录

- `Philosophy.md` —— 设计思想与关键决策
- `doc/PASM.ts` —— 机器模型与设计意图
- `doc/PASM_spec.md` —— 语言规范（基本特征）
- `doc/character.md` —— 指令性质（交换性 / 结合性 / 溢出 / NaN 语义）
- `doc/log.md` —— 发展日志（重要设想与事件）
- `bnf/PASM.bnf` —— 文法
- `impl/pasm.py` —— Python 解释器（含写独占检查）
- `impl/example.pasm` —— 示例
- `MLIRPASM/` —— MLIR dialect 风格平行实现（IR / dialect / 解析 / verifier / 参考解释器）

## 快速开始

```console
$ python impl/pasm.py impl/example.pasm
```

## License

Apache License 2.0，见 [LICENSE](LICENSE)。