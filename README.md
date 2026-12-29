# PASM —— 并行汇编语言

PASM（Parallel ASseMbly）是一种定制的**并行汇编语言**，定位为「高级语言 → PASM → 真机 / LLM / WASM」的**中间层**，用于把**上层软件设计**与**底层虚拟机 / 硬件设计**分隔开，让两者各自独立进化、自动获益——上层代码无需改写即可从新的硬件设计中受益，底层实现可自由替换。

它的价值主张不是「跑得更快」，而是**可形式化验证 + 硬件无关 + 时间确定**：并行正确性被写进语言本身，变换（重排 / 融合 / 并行化）的等价性可证，时间行为可静态分析。

> **实现状态**：语言已重构为 **TB/MB 时空模型**（见 `notes/note3.md`、`notes/note4.md`），当前工具链为 **Go 实现**（`go/`：`cc` 检查+链接、`emulator` 仿真）。`impl/`（Python）与 `MLIRPASM/` 为**旧版，逐步废弃中**，仅作对照、不再新增特性。

## 为什么是 PASM

- **写独占是语言定律**：同一 CSU 子块内每个存储区至多被写一次（CREW），违反即加载期报错——你写不出数据竞争的程序。
- **单一共享内存 SM**：数据流退化为最简的 `SM → 计算 → SM`，无私有内存、无隐式别名。
- **显式优于隐式**：依赖、时隙、性能需求全部显式声明，后端无需猜测。
- **接口即信息契约**：PASM 表达「做什么」并携带后端优化所需的意图信息，实现层决定「怎么做」——既保持逻辑与时序稳定，又给后端充分利用机器性能的优化空间。
- **零耗时 + 时隙网格**：运算 / 拷贝视为瞬时，时间以整数时隙（暂定 1ps）表达，是 WCET 可静态分析的来源。

更完整的设计思想与决策见 [Philosophy.md](Philosophy.md)。

## 语言速览

| 概念 | 语法 | 说明 |
| --- | --- | --- |
| 常量写入 | `set SM[a] v` | 把常量 `v` 写入 `SM[a]` |
| 数据搬运 | `cp SM[start=a,len=n] SM[start=b,len=n]` | 逐字拷贝 `n` 个字 |
| 标量运算 | `OP[op(w1,w2->wo)] srcA srcB dst` | 位宽签名可选 |
| 并行运算 | `PARALLEL.OP[op(w1,w2->wo),count=N] a b c` | `N` 个元素逐元素并行 |
| 归约 | `REDUCE.OP[op(win->wacc),count=N,init=I] src dst` | `N` 元素归约为 1 标量 |
| 数据并行 | `@@cores(N)` + `start=基址+self` | 一条指令在 `N` 个核上各执行一份 |
| 宏指令 | `@macro name(in a, out b) { @private t = 1 ... }` | 纯函数，加载期内联展开 |
| 服务单元 | `csu name { compute{} copy{} io{} }` | 按 `compute → copy → io` 顺序执行 |
| 控制流 | `JMP` / `BEZ` / `BNEZ` / `NEXT` / `HALT` | 图灵完备 |

- 位宽：`BYTE`=8 / `WORD`=16 / `DWORD`=32（无符号整数，模 2^w 回绕）、`F32`=32 位 IEEE 754 浮点；省略签名时按缺省（整数 `DWORD`、浮点 `F32`）。
- 一元运算（`NOT`/`NEG`/`ABS`/`POPC`/`CLZ` 及 `ITOF`/`FTOI`）用二元形式 `OP[op] src dst`，输入输出空间分离。
- 写独占检查**下放到子块内**：同一子块内每地址至多写一次，跨子块允许多次写（如 `compute` 写 → `copy` 读+写）。
- `;` 之后到行尾是注释；`@name(...)` 是 CSU 级标注，`@@name(...)` 是文件级标注。

完整规范见 [doc/PASM_spec.md](doc/PASM_spec.md)，文法见 [bnf/PASM.bnf](bnf/PASM.bnf)。

## 快速开始

**当前工具链（Go）**，要求 Go 1.27+：

```console
$ cd go
$ go build -o bin/cc ./cmd/cc
$ go build -o bin/emulator ./cmd/emulator
$ ./bin/emulator sample/add.pasm
$ ./bin/cc check sample/scale.spec sample/scale.impl
$ ./bin/cc link sample/macro_main.pasm sample/macro_lib.pasm -o sample/merged.pasm
```

**旧版（Python，已废弃，仅对照）**：

```console
$ python impl/pasm.py impl/example.pasm
```

也可用 MLIR dialect 风格的平行实现（同一套源文件）：

```console
$ python MLIRPASM/interpreter.py impl/example.pasm
```

运行测试：

```console
$ python impl/test_width.py
$ python impl/test_subbeat.py
$ python impl/test_orderauto.py
$ python MLIRPASM/test_mlir_pasm.py
$ python MLIRPASM/test_interpreter.py
```

## 基本示例

### 1. 标量运算（set / cp / OP）

```pasml
; SM[2] = SM[0] + SM[1] = 5 + 3 = 8，再拷贝到 SM[10]
csu add {
    set SM[0] 5
    set SM[1] 3
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    cp SM[start=2,len=1] SM[start=10,len=1]
}
```

### 2. 位宽签名与回绕

```pasml
; 200 + 100 = 300，按 BYTE（8 位）模 2^8 回绕为 44
csu wrap {
    set SM[0] 200
    set SM[1] 100
    OP[ADD(BYTE,BYTE->BYTE)] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
}
```

### 3. 并行运算 PARALLEL.OP

```pasml
; SM[10..13] = SM[20..23] + SM[30..33]（逐元素，可并行）
csu par {
    set SM[20] 1
    set SM[21] 2
    set SM[22] 3
    set SM[23] 4
    set SM[30] 10
    set SM[31] 20
    set SM[32] 30
    set SM[33] 40
    PARALLEL.OP[ADD(BYTE,BYTE->BYTE),count=4] SM[start=20,len=4] SM[start=30,len=4] SM[start=10,len=4]
}
```

### 4. 归约 REDUCE.OP

```pasml
; SM[100] = SUM(1,2,3,4) = 10（init 省略时按算子取单位元，SUM=0）
csu red {
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    REDUCE.OP[SUM(BYTE->WORD),count=4] SM[start=0,len=4] SM[start=100,len=1]
}
```

### 5. 数据并行 self

```pasml
; 4 个核各自把 SM[100+self] 加倍写入 SM[200+self]
@@cores(4)
csu dbl {
    set SM[100] 1
    set SM[101] 2
    set SM[102] 3
    set SM[103] 4
    OP[ADD] SM[start=100+self,len=1] SM[start=100+self,len=1] SM[start=200+self,len=1]
}
```

### 6. 宏指令 @macro + @private

```pasml
; 点积宏：dst = a[0]*b[0] + a[1]*b[1]，中间乘积放私有临时区 prod
@macro dot2(in a, in b, out dst) {
    @private prod = 2
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=a,len=2] SM[start=b,len=2] SM[start=prod,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=prod,len=2] SM[start=dst,len=1]
}

csu main {
    set SM[0] 1
    set SM[1] 2
    set SM[10] 5
    set SM[11] 6
    @dot2(0, 10, 20)   ; SM[20] = 1*5 + 2*6 = 17
}
```

### 7. 控制流

```pasml
; 若 SM[0] != 0 则跳转，跳过 SM[1] 的写入
csu branch {
    set SM[0] 1
    BNEZ SM[start=0,len=1] done
    set SM[1] 99
done:
    set SM[2] 5
}
```

### 8. CSU 子块与服务契约

```pasml
; 三个子块按 compute → copy → io 执行；in/out 声明输入/输出接口
@task_tick_count(100)
csu step {
    in  { SM[start=0,len=1] }
    out { SM[start=10,len=1] }
    compute { set SM[0] 5 }
    copy    { cp SM[start=0,len=1] SM[start=10,len=1] }
    io      { }
}
```

更多样例见 [sample/](sample/)（含矩阵乘法）。

## 项目结构

- `Philosophy.md` —— 设计思想与关键决策
- `doc/PASM.ts` —— 机器模型与设计意图
- `doc/PASM_spec.md` —— 语言规范
- `doc/character.md` —— 指令性质（交换性 / 结合性 / 溢出 / NaN 语义）
- `doc/log.md` —— 发展日志
- `bnf/PASM.bnf` —— 文法
- `impl/pasm.py` —— Python 解释器（写独占 / @order_auto 检查 + 分析工具）
- `impl/linker.py` —— 链接器（宏合并 / 地址重定位 / 时间偏移）
- `impl/example*.pasm` —— 示例
- `MLIRPASM/` —— MLIR dialect 风格平行实现（IR / dialect / 解析 / verifier / 参考解释器）
- `sample/` —— 完整样例（矩阵乘法等）
- `test/` —— 链接器用例
- `notes/` —— 需求与设计笔记（note1 / note2）

## 许可证

Apache License 2.0，见 [LICENSE](LICENSE)。
