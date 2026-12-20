# MLIRPASM —— PASM 的 MLIR dialect 风格实现规范

> 本文件描述 `PASM/MLIRPASM/` 下按 MLIR dialect 玩法实现的 PASM，
> 是 `impl/pasm.py`（原始解释器）的**平行探索实现**，用于验证：
> PASM 的语义（显式内存 + 写独占 + csu 时序 + 纯函数块 + @order_auto）
> 能否在 dialect 风格下无损保留。
>
> 实现文件：
> - `ir.py` —— MLIR 风格核心 IR（Operation / Region / Block / Dialect / Attr / Type / Value）
> - `pasm_dialect.py` —— PASM dialect 的 op 定义与读写区域提取
> - `parser.py` —— PASM 文本 → IR 的解析器
> - `checker.py` —— verifier（写独占 / @order_auto / 块纯度）
> - `interpreter.py` —— 参考解释器（执行语义 + call 内联 + self 展开两个 lowering pass）
> - `test_mlir_pasm.py` / `test_interpreter.py` —— 验证脚本

## 1. 定位

MLIRPASM 不是要替代 `impl/pasm.py`，而是一次**架构实验**：把 PASM 建模为一个 MLIR
dialect，观察「哪些语义能原样保留、哪些语义在 SSA/region 世界里有张力」。

核心结论（详见 §6 差异说明）：PASM 的**检查规则**（写独占、order_auto、块纯度）可以
几乎逐行移植到 Operation 层，说明「可验证」这一核心价值在 dialect 风格下可以保留；
但「写独占是语言定律」这一点从**先天约束**变成了**verifier 约定**——这是最本质的差异。

## 2. 核心 IR 结构（ir.py）

模仿 MLIR 的核心抽象（Python 实现，非 LLVM/MLIR 官方）：

| 抽象 | 说明 |
|------|------|
| `Attr` | 属性：`IntAttr` / `StrAttr` / `BoolAttr` / `FloatAttr` / `ArrayAttr` / `RegionAttr` |
| `Type` | 类型（`i32` / `f32` / `index`） |
| `Operation` | 操作：`name` + `operands` + `results` + `attrs` + `regions` |
| `Block` | 基本块：有序 op 序列 + 块参数 |
| `Region` | 区域：一个或多个 Block 的容器 |
| `Dialect` | 方言：op 命名空间 + verifier 分派 |
| `Value` | SSA 值：`OpResult` / `BlockArgument` |

**核心设计选择**：PASM 的内存区域（`SM[start,len]`）建模为
**`RegionAttr`（区域描述符 attribute）**，而非 SSA `memref` + `load/store`。理由：

- 保留 PASM 的「显式内存」语义——数据仍通过内存区域流动，不强制 SSA 化；
- 写独占、order_auto 检查可以直接对描述符做重叠判定（无需先做 SSA 依赖分析）；
- 避免「过早 lowering 成 load/store」导致高层语义丢失（这是 §6 差异 3 的核心）。

## 3. PASM dialect op 定义

op 名统一为 `pasm.*`，属性即语义。原始语句 → op 映射：

| 原始 PASM | op | 关键属性 |
|-----------|-----|---------|
| `set SM[a] v` | `pasm.set` | `target: RegionAttr`, `value` |
| `cp src dst` | `pasm.cp` | `src`, `dst: RegionAttr` |
| `OP[op(w1,w2->wo)] a b c` | `pasm.op` | `opcode`, `w1/w2/wo`, `a`, `b`, `c`（二元） |
| `OP[op(win->wo)] src dst` | `pasm.op` | `opcode`, `win/wo`, `src`, `dst`（一元） |
| `PARALLEL.OP[op(w1,w2->wo),count=N] a b c` | `pasm.parallel` | `opname`, `w1/w2/wo`, `count`, `a/b/c` |
| `REDUCE.OP[op(win->wacc),count=N,init=I] src dst` | `pasm.reduce` | `opname`, `win/wacc`, `count`, `init`, `src/dst` |
| `JMP l` / `BEZ` / `BNEZ` | `pasm.jmp` / `pasm.bez` / `pasm.bnez` | `label`, (`region`) |
| `FAA` / `CAS` | `pasm.faa` / `pasm.cas` | `r1/r2(/r3)` |
| `BARRIER` | `pasm.barrier` | — |
| `NEXT n` / `HALT` | `pasm.next` / `pasm.halt` | `name` / — |
| `csu [name] { compute{} copy{} io{} in{} out{} }` | `pasm.csu` | `name`, `order_auto`, `task_tick_count`, `start_at_offset`, `inputs`, `outputs`；三个 region = compute/copy/io 子块 |
| `@macro name(params) { @private ... }` | `pasm.macro` | `name`, `params`, `outs`, `privates`；region = 宏体 |
| `@name(args)` | `pasm.call` | `name`, `args` |
| `@@cores(N)` | `pasm.module` 属性 | `cores` |

`RegionAttr`（内存区域描述符）：

```
RegionAttr {
  start: int | str,         # 起始地址；str 表示块参数名
  length: int,
  self_off: bool,           # 地址是否含 +self 偏移
}
```

## 4. 检查器（verifier）

`checker.verify(module)` 依次运行三个检查，逻辑与 `pasm.py` 几乎逐行对应：

1. **写独占（CREW）**：每个子块（compute/copy/io）内，两个 op 写 SM 的区域重叠 → 报错；
   跨子块允许同一地址多次写（如 compute 写 → copy 读+写）；`pasm.faa` / `pasm.cas` /
   同步 / 控制流 / 宏调用豁免。
2. **@order_auto**：带 `order_auto=true` 的 csu 内，禁止控制流 / 同步 / 原子，
   且任意两 op 对同区域的访问仅允许 RAW（前写后读），禁止
   WAR（读后写）、WAW（写写）、in-place。每个子块独立检查。
3. **@macro 纯度**：`pasm.macro` 体内禁止硬编码 SM 地址；写 SM 的参数必须是
   `out`，读 SM 的参数必须是 `in`；`@private` 私有区豁免（可读可写）。

**移植性证据**：`checker.py` 的 `verify_order_auto` 与 `pasm.py` 的
`check_order_auto` 是逐行对应的——只是把 `Stmt(kind, args)` 换成
`Operation(name, attrs)`、把 `Region` 换成 `RegionAttr`。这说明 PASM 的检查语义
不依赖「显式内存 + 解释器」的编程模型，在 dialect 的「op + 描述符 + region」下同样成立。

## 5. 文本格式

解析器接受**原始 PASM 语法**（不变），IR 可打印为 MLIR 风格文本：

```
pasm.module
pasm.csu {"name" = "csu0", order_auto = true}
  pasm.set {target = SM[start=0,len=1], value = 1}
  pasm.cp {src = SM[start=0,len=1], dst = SM[start=10,len=1]}
```

## 6. 与原始 PASM 的差异（重点）

以下差异按「语义影响程度」排序。核心原则：**检查规则语义等价，但「约束的强度」和
「执行语义的归属」发生了迁移**。

### 差异 1：写独占从「语言定律」降级为「verifier 约定」（最本质）

- 原始 PASM：写独占是**编程模型的一部分**——解释器在 `load()` 阶段强制执行，
  违反即拒绝运行，用户**无法**写出违反写独占的程序。
- MLIRPASM：写独占是 **`checker.verify` 的一个检查**——`pasm.cp` 等 op 本身不限制
  写哪个区域，任何人都可以构造「写 SM 重叠」的 IR，只是标准 verifier 会报错。
- 后果：在 dialect 风格下，写独占**可被绕过**（写一个不跑 verifier 的 pass，或定义
  新的 op）。这正是之前讨论「进入 MLIR 可能丧失核心价值」的担忧的具体体现：
  **可验证性从「语言保证」变成了「工具约定」**。

### 差异 2：内存从「隐式全局状态」变为「显式描述符 attribute」

- 原始 PASM：SM 是全局数组，指令通过地址读写全局状态（单一共享内存，无 CPU 私有内存）。
- MLIRPASM：内存区域是 `RegionAttr`（描述符），附在 op 上；IR 本身**不持有**内存
  状态，op 通过描述符声明「读哪里 / 写哪里」。
- 后果：IR 成为「静态描述」，与具体内存状态解耦。这是 SSA/纯函数化的必然结果，
  语义等价（描述符唯一确定了访问区域），但「执行时的内存值」不再属于 IR 的范畴。

### 差异 3：执行语义从「解释器顺序执行」迁移到「lowering pass + 参考解释器」

- 原始 PASM：`pasm.py` 的解释器按 csu 顺序、指令顺序执行，`run()` 产出结果。
- MLIRPASM：`interpreter.py` 提供参考解释器——执行前先做两个 lowering pass
  （`inline_calls` 内联宏调用、`expand_self` 展开核号参数化），再顺序执行 csu
  （compute → copy → io）。执行语义（内存模型 / 运算单元 `do_op` / 控制流 / 位宽签名）
  与 `pasm.py` 逐行一致，`test_interpreter.py` 10 个用例全部通过。
- 后果：执行语义在 dialect 风格下**可以等价复现**（差异 3 的正面结论）。但
  「零耗时假设」「csu 全局同步」这些时序语义的 lowering 保持（如何映射到真实
  硬件）仍是开放问题（与「PRAM→真实硬件」的鸿沟同源）。

### 差异 4：csu 从「语法结构」变为「region op」

- 原始 PASM：`csu { ... }` 是语法结构，全局同步语义内建于语言，内部再分
  compute / copy / io 三个子块。
- MLIRPASM：`pasm.csu` 是带三个 region 的 op（compute / copy / io），每个子块 region 内
  op 满足「同一时隙 + 写独占」，跨子块允许同一地址多次写。
- 后果：语义等价（子块 region 即时隙阶段边界），但「全局同步」的语义需要 verifier /
  lowering 显式维持，而非语法自动保证。

### 差异 5：@macro 从「内联宏」变为「function-like op」

- 原始 PASM：`@macro` 在加载期**内联展开**，是宏（无隔离性、无调用开销概念）。
- MLIRPASM：`pasm.macro` 是 function-like op（region + 形参 + 纯度约束），调用是
  `pasm.call`，语义上应满足 `IsolatedFromAbove`（宏体不引用外部值）。
- 后果：MLIR 风格**更强**——宏是「隔离的纯函数」，而非「文本内联」。这是少数
  MLIRPASM 比原始 PASM **约束更严**的地方（原始 PASM 的 @macro 靠约定，MLIRPASM
  的 function-like 语义可静态检查隔离性）。

### 差异 6：self 从「加载期展开」推迟到「lowering」

- 原始 PASM：`self` 在 `expand_self()` 阶段展开为每条核一份指令。
- MLIRPASM：`self` 保留为 `RegionAttr.self_off == true`，在 `expand_self` lowering
  pass 中展开——执行前的两个 lowering（`inline_calls`、`expand_self`）与原始 pasm.py
  的 `expand_blocks` / `expand_self` 对应。
- 分层差异：`interpreter.run_src` 与 `impl/pasm.py` 的 `load()` 对齐，把检查分成
  两阶段——展开前做 `@macro` 纯度检查（符号名 / 私有区尚在），展开后做写独占 +
  `@order_auto` 检查（宏已内联、self 已具体化），因此**写独占 / order_auto 覆盖了
  self 展开后的跨核冲突**。而 `checker.verify()`（供静态 IR 验证用，不展开）仍对
  `self_off` / 符号地址保守放行（`regions_overlap` 返回不重叠）。

## 7. 结论与开放问题

**已验证**：PASM 的三个检查器（写独占 / order_auto / 宏纯度）可以无损移植到
Operation 层，说明「可验证」的核心价值在 dialect 风格下**规则层面成立**。

**核心张力**：差异 1 揭示——「语言定律 → verifier 约定」的迁移，使 PASM 的
「先天可验证」变成「后天可检查」。这是「进入 MLIR 生态」的代价，与之前讨论一致。

**开放问题**：
1. 执行语义（零耗时、csu 同步）在 lowering 时如何保持？（与 PRAM→硬件同源）
2. self 展开后的跨核写独占检查已随 `run_src` 的两阶段检查对齐 `load()`（见差异 6）；
   静态 `verify()` 路径（不展开）仍保守放行，是否要统一由调用方选择。
3. 若移植到真正的 LLVM/MLIR（C++ + TableGen ODS），`RegionAttr` 应建模为 dialect
   attribute 还是 `memref` + `memory_space`？（本实现选择 attribute，保留高层语义）