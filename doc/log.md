# PASM 发展日志

> 按时间正序记录 PASM 发展过程中的重要设想与事件（越晚的越靠后）。
> 早期设想的具体日期未记录，欢迎补充。

---

## 早期 · 日期未记录

### 机器模型与核心语句设想
PASM 定位为并行汇编语言，作为中间层 / 目标层语言，便于进一步编译到真机汇编、LLM 后端或 WASM。

- 机器模型：共享内存 SM（容量无限）+ CPU 核（数量无限）+ 统一时钟节拍；
- 零耗时假设：拷贝与运算视为瞬时；
- 数据流：`SM → 计算 → SM`；
- 核心语句：`set`（常量写入）、`cp`（数据搬运）、`OP`（标量运算）。

### 可计算性、普适性与性能分析
- 论证图灵完备：无限存储 + 数据移动 + 控制流后严格成立；
- 模型普适性：PASM ≈ 共享内存 PRAM，可表达 SIMD / MIMD / 消息传递 / 数据并行；
- 性能画像：理论无限并行（延时设 0），实际性能 ≈ 1 /（全局同步次数 × 访存延迟）；
- 加载方案：宿主解释器 / AOT 编译 / 自举 loader 三选一。

### 最小图灵完备版落地
- 给出可直接运行的 BNF 文法 + Python 解释器骨架；
- 补齐控制流 `JMP / BEZ / BNEZ / NEXT / HALT`、原子 `FAA / CAS` 与同步 `BARRIER`；
- 约定 32 位字长、顺序一致语义。

### PASM.ts 更新：并行指令与元数据
- 新增 `PARALLEL.OP` 逐元素并行运算（位宽签名 + count）；
- 新增标注语法 `@name(args)`（指令级）/ `@@name(args)`（文件级）；
- 新增分号注释 `;`、节拍声明 `delta_t`、beat 新语法 `beat:{...};`。

---

## 2026-12-13

### 建立 PASM/ 目录，实现 PASM v2
- 新建 `PASM/{doc,bnf,impl}` 目录，拷贝历史文档；
- 编写 `PASM.bnf`（对齐 PASM.ts）、`pasm.py` 解释器、`PASM_spec.md`；
- 实现 v2 新特性：`PARALLEL.OP`、标注、注释、`delta_t`、beat 新语法；
- `example.pasm` 运行验证通过。

### 加入 REDUCE.OP 归约指令
- 语法：`CPU[k].REDUCE.OP[SUM(BYTE->WORD),count=N,init=0] src dst`；
- 支持 `SUM / PROD / MIN / MAX / AND / OR / XOR`，`init` 可省略（按算子取单位元）；
- 修复算子名映射（`SUM`→`ADD`、`PROD`→`MUL`）与 `PROD` 单位元判断两处 bug，专项测试通过。

### 设计目的写入 spec：软件 / 硬件解耦
- 明确 PASM 的设计目的：分隔上层软件设计与底层虚拟机 / 硬件设计，各自独立进化、自动获益；
- 三个前提：抽象合理、普适足够、代码变换支持；
- 零耗时假设被认定为已知缺陷，待机器模型补丁（引入访存 / 同步成本模型）。

### 存储一致性模型设想：写独占 + 静态同时写检查
- CREW 式模型：同一 beat 内多核写同一区域 → 加载期静态检查、直接报错；并发读安全；
- 「先读后写、读写错开」排除读-写未定态；`FAA` / `CAS` 豁免；
- 检查器已实现于 `pasm.py` 的 `load()`（`write_region_of` + `check_write_exclusive`，SM 写区间重叠检测）；
- `example.pasm` 相应调整：去除 beat 内对 SM[1] 的重复写，使每个 beat 每地址至多写一次。

### 性能问题架构：需求声明与后端职责分离
- 性能问题分两面：应用侧（deadline / 吞吐等性能需求声明）与机器侧（时间 / 存储有限）；
- 机器具体性质不进入 IR（保持可移植），交由后端重构 / 调度 / 负载均布；
- PASM 职责定位为：表达逻辑 + 声明性能需求 + 提供优化指引 / 限制；
- 零耗时假设作为 IR 层逻辑时序简化保留，真实时间与成本模型归后端。

### PTX 互译假想试验
- 做 PASM ↔ PTX 互译推演：thread↔核、global↔SM、寄存器↔M、redux.sync↔REDUCE 对应自然；
- 发现主要障碍是标量类型系统（PASM 缺浮点），并行原语与 PTX 反而高度同构；
- 结论：多级内存、谓词寄存器视为糟粕不引入，位处理暂缓，浮点优先补齐。

### 浮点扩展：f32 加入
- 新增 f32 浮点类型与操作码：`FADD` / `FSUB` / `FMUL` / `FDIV` / `FMIN` / `FMAX`；
- 浮点比较 `FEQ` / `FNE` / `FLT` / `FLE` / `FGT` / `FGE`；转换 `ITOF` / `FTOI`；
- `set` 支持浮点字面量；`REDUCE` 加 `FSUM` / `FPROD` / `FMIN` / `FMAX`；`PARALLEL`/`REDUCE` 位宽词加 `F32`；
- 不引入多级内存、谓词寄存器（糟粕）；位处理（popc/clz 等）暂缓。

### 一元运算二元化 + 位运算引入
- 一元运算（`ITOF` / `FTOI` 及位操作）从「三元 + 被忽略操作数」改为二元形式 `OP[op] src dst`，输入输出空间分离；
- 引入位运算 `NOT` / `NEG` / `ABS` / `POPC` / `CLZ`（二元形式）；
- 加 in-place 检查：一元运算输入与输出重叠即报错，堵住「读写同空间」绕过写独占检查的漏洞。

### Spatial（Verilog/Scala）互译假想试验
- 模型对应：`Foreach`↔`PARALLEL.OP`/跨核、`Reduce`↔`REDUCE.OP`、`Sequential`↔beat 序列、Registers↔`M` 对应自然；
- 核心困难是流水线时间语义：Spatial 的 `Pipe` 需多节拍模拟，其中「批量流水」可等价模拟，「逐数据重叠流水」在 PASM 的全局同步批量节拍下无一一等概念，需后端软件流水化；
- SRAM 层次、Stream 流式、cycle 级性能参数（II/latency）在 PASM 无对应，属机器性质不引入；
- 结论：空间并行部分互译顺，时间流水部分语义有缺口，印证「调度 / 性能归后端」的分层取舍。

### x86 / ARM 互译假想试验
- 标量 / 控制流 / 原子 / 浮点均直接映射，难度低；`PARALLEL.OP`↔SSE/AVX/NEON、`REDUCE.OP`↔SIMD 归约属成熟技术；
- 主要困难在并行模型：无限核 + 统一节拍 + 零耗时，需后端「收紧」为有限核 + 真实线程 + 真实延迟，核心是 beat 融合与软件流水；
- 显式数据流（SM→M→SM）是有利因素，利于寄存器分配与访存优化；
- 结论：指令好翻译、模型难落地；x86 与 ARM 难度相当，差异仅在原子与 SIMD 的具体指令。

### 实现 self：核号参数化（数据并行）
- 引入 `@@cores(N)` 声明核数、`CPU[self]` 核号参数化、`start=基址+self` 地址表达式；
- 加载期把含 self 的指令展开为每条核一份（核 0..N-1），再做写独占检查；
- 解决「同一操作序列分布到不同 CPU 处理各自数据」的点积类数据并行场景。

### 实现 @block：指令块内联复用
- 引入 `@block name(params) {...}` 定义指令块、`@name(args)` 内联调用；
- 块参数可出现在地址表达式（`start=参数` / `start=参数+self`），实参替换形参，支持嵌套调用；
- 块定义需在使用之前；与 `self` 组合表达「同一操作序列 + 数据并行」的点积场景。

### PyTorch / Mojo / CUDA C++ → PASM 互译假想试验（前端方向）
- 便利性与「离 PASM 抽象层次的距离」正相关：CUDA C++ 最近、Mojo 次之、PyTorch 最远；
- 共同优点：数据并行是三者核心也是 PASM 强项，`@block` + `self` 正好覆盖；统一目标可实现多后端；
- 共同难点：抽象层次差距（PyTorch 需 Inductor 式 lowering）、动态 shape、多级内存缺失（CUDA shared memory）、控制流弱、无 call；
- 结论：PASM 定位是「算子级 IR」，经算子 lowering 后三者都顺；离算子越近越方便。

### @block 纯函数化：in/out 参数与加载期检查器
- 明确 `@block` 为纯函数块（内存区→内存区映射），与 PASM 数据流宗旨一致；call 不需要（内联等价、契合空间并行）；
- 参数区分 `in` / `out`（默认 in）；三条规则：输入输出只经参数、`M` 为块内临时态、禁止硬编码全局 SM 地址；
- 加载期检查器实现（`check_block_purity`）：in/out 方向检查 + 禁止硬编码 SM 地址；「M 临时态」作为编程约定不静态检查。

### PASM vs PTX（及既有 IR）：定位与优劣分析
- 定位差异：PTX 是「贴近硬件的目标 IR」，PASM 是「算子级中间 IR」，非替代关系；
- 表达力：PTX 宽深（贴硬件），PASM 聚焦（map/reduce/纯函数）；
- 变换/重构：PASM 强（纯函数 + 显式数据流 + 写独占），PTX 受限（SIMT/内存层次）；
- 无关性/普适性：PASM 高（核心价值），PTX 低（NVIDIA 锁定）；
- 优化能力：PTX 已兑现（硬件指导），PASM 潜力高、未兑现；
- 理论：PASM 基于 PRAM（可形式化验证），PTX 基于 SIMT（厂商实现）；
- 结论：PASM 用「不做优化、不绑硬件」换「可移植 + 可验证 + 好变换基础」，代价是性能推给后端；最合理是编译链各占一层（PASM → 后端 → PTX）。
- 时间确定性（第三个优点）：beat + 零耗时 + 写独占 → 逻辑时序确定（beat 数可静态分析，利于 WCET 分析）；
  兑现需后端成本模型（每 beat 物理成本）+ 硬件确定性；零耗时的「性能失真」与「确定性来源」是一体两面。

### PASM 的理论支撑：并行计算理论与变换代数
- 并行计算理论：PASM ≈ 共享内存 PRAM，精确落在 CREW；可引用 NC 类、P-complete、Brent 定理、经典 PRAM 算法（前缀和 / 归约 / 排序 / 矩阵）；
- 变换代数：纯函数块 + 写独占 + 显式数据流 + 操作码代数性质 → 等式推理，变换等价可证明（PTX/自研 IR 难做到）；
- 工业价值：可验证（优化不改语义可证）、可移植、时间确定性（WCET）；
- 兑现差距：理论成熟、工程待建——需后端（收紧 PRAM 到真实硬件）、优化器（实现变换 pass）、验证工具（机械检查等价性）；
- 一句话：PASM 省掉「从零建模并行模型与变换规则」，代价是把它落地成工具链。

### 引入 @order_auto：块内次序自动推导标注
- 初版设计为 `@order_free(true)`（要求块内指令完全独立、零读写依赖），实测发现过于严格，限制了适用范围；
- 反思后改为 `@order_auto(true)`：声明 beat 内指令执行次序**可自动推导**，允许「依次写入」、禁止「循环写入」；
- 关键洞察：PASM「读多个、写一个」的指令模型下，任何写依赖环必然伴随 WAR（读后写）或 WAW（写写），
  因此加载期只需禁止 in-place / WAR / WAW、仅保留 RAW（前写后读），即精确等价于「依赖图无环」，无需显式建图判环；
- 检查器 `check_order_auto` 接入 `load()`：无控制流 / 同步 / 原子 + 仅允许 RAW；
- 块调用内联展开、`self` 具体化后统一纳入检查，与 @block、self 数据并行协同；
- 架构取舍讨论：依赖分析放前端会因「DAG 固化成固定顺序」而丢失并行性信息、且前端无法预知目标硬件，
  故依赖信息以「可重排声明」保留在 PASM 层，后端做目标相关调度；符合「分离进化」立身之本。

### PASM 定位与必要性评述（vs PTX / ROCm / CANN / Mojo / Triton）
- 层次厘清：PyTorch（框架）→ Triton/TVM/Inductor（算子 DSL）→ PTX/ROCm/CANN（目标 IR/平台）→ 硬件 ISA；
  PASM 想占 Triton 那一层，ROCm/CANN 是 PASM 未来「发射到」的目标，非同层替代关系，真正对标的是 Triton/TVM；
- 好的方面（差异化）：可验证性是唯一硬差异化（纯函数 + 写独占 + 显式数据流 + 操作码代数 → 变换等价可证，
  PTX/ROCm/启发式优化做不到）；时间确定性（beat + 零耗时 → WCET 可静态分析）；硬件无关统一并行模型（PRAM/CREW）；
  `@order_auto` 把依赖信息以声明传到后端而非固化顺序；
- 坏的方面（挑战）：性能落地鸿沟最大（PRAM→真实硬件「收紧」未做，性能未兑现，目前仅解释器）；生态从零
  （Triton 已被 PyTorch 采用、MLIR 是行业基础设施，PASM 的 PRAM 抽象与 SSA 系差异大、工具链需重造）；
  定位尴尬（中间层挤满 MLIR/TVM/StableHLO）；「不优化不绑硬件」的代价是性能不确定，主流 ML 训练/推理不买单；
- 诚实结论：若目标是工业 GPU 性能，PASM 无必要性（Triton 已覆盖且更好用）；必要性只成立于「可形式化验证 +
  硬件无关 + 时间确定」的窄命题（安全关键/认证/可证明优化/教学研究）；价值兑现押在两个未建工程——
  PRAM→硬件编译后端 + 机械化等价性验证工具；
- 一句话：PASM 用「放弃性能确定性、放弃生态」换「可验证 + 可移植 + 时间确定」，学术/安全关键划算、主流 ML
  性能市场不划算；最佳姿态是做好「可证明正确的中间层」，而非替代 ROCm/CANN。

### PASM 作为 MLIR dialect 的可行性讨论（暂不实施）
- 设想：把 PASM 建模为一组 MLIR dialect，复用 verifier / pass / pattern-rewriting / lowering 基础设施，
  进入 MLIR 生态，正面消解「生态从零、工具链需重造」的致命弱点；
- 概念映射几乎一一对应：SM/M ↔ memref(memory_space)、self ↔ gpu.thread_id、beat ↔ pasm.beat(region)、
  指令 ↔ pasm.* op、@block ↔ function-like op(IsolatedFromAbove)、写独占/order_auto ↔ verifier/attribute；
- 关键设计抉择：必须保留高层 dialect 语义（不提前展开成 load/store），写独占与 order_auto 落在 verifier 层，
  lowering 到 memref/gpu/LLVM 分阶段做；
- 边界清醒：MLIR 给基础设施、不给语义（写独占/PRAM 语义仍需自建）；「基于 MLIR」非差异化（Mojo/Triton/IREE
  皆然）；PRAM→真实硬件 lowering 的难度不因 MLIR 而减少；
- 核心担忧（决定暂缓）：编程模型并不相同——PASM 是「显式内存 + 写独占 + beat 全局同步 + 零耗时」，
  MLIR 是「SSA 值 + load/store + 局部 barrier + 真实执行」；PASM 的可验证性 / 变换等价可证，恰恰来自其受限的、
  语言级的强约束，进入 MLIR 后这些约束从「语言定律」降级为「verifier 约定」——可被绕过、可被任意 op 组合稀释；
  即「特异性换通用性」，而特异性正是 PASM 的核心价值；
- 权衡结论：进 MLIR 解决「生态」问题，但可能支付「语义强度」的代价，二者未必两全；暂不实施，
  待明确 PASM 的核心价值（可验证 / 写独占 / beat 时序）能否在 MLIR 的 SSA 世界中被无损保留后再定。

### PASM vs TVM / Triton：生态位、性能 IR vs 模型 IR 与通用性之轴
- 生态位：三者同处「高级语言 → IR → 硬件/后端」中间层，且都在向 MLIR 收敛；但抽象层次不同——
  Relay/Relax（图级）> HLO≈Triton（块级）> TIR/Halide（循环级）> PASM（beat/指令级），PASM 最底层、最像汇编；
- 最本质分野：TVM/Triton 是「性能 IR」（真实硬件导向，IR 编码访存层级/线程绑定/coalescing/调度，目标榨性能）；
  PASM 是「模型 IR」（理论模型导向，PRAM 语言化，零耗时假设，目标可静态验证 + 可移植，性能靠 @deadline/@throughput 声明而非编码）；
  一句话：前者回答「怎么跑得快」，后者回答「什么是合法并行」；
- 逐维度对比：
  - 数据模型：TIR/Triton 用张量+buffer+tile；PASM 用显式搬运 SM→M→算→M→SM，只有 start/len 地址区间，无张量概念；
  - 同步模型：TVM/Triton 的 barrier 由编译器隐式插入；PASM 的 beat 是语言级一等公民（全局同步即语法结构）；
  - 正确性：TVM/Triton 数据竞争靠测试兜底；PASM 写独占（CREW）是加载期静态检查的硬定律，写不出违反它的程序；
  - 性能：TVM/Triton 真实延迟建模 + auto-tune；PASM 零耗时（理论无限并行），真实成本归后端；
  - 目标硬件：TVM 最广（CPU/GPU/TPU/FPGA/ASIC）；Triton 主 NVIDIA GPU；PASM 目前仅抽象机器（真机/LLM/WASM 仍是后端设想）；
- PASM 独有特色（他人没有）：写独占作为语言定律；零耗时+beat 时序（PRAM 同步步语法化）；@order_auto（依赖导向的调度空间声明，RAW-only）；
- 通用性之轴（回应「大家都有通用性」）：三者通用但轴不同——TVM 通在「硬件」（一套算子多硬件）、
  Triton 通在「算法」（GPU 通用块级计算，绑定 tile/线程块心智）、PASM 通在「并行模型」（PRAM 覆盖 SIMD/MIMD/消息传递/数据并行）；
  故「模型语义层面 PASM 最高、工程落地层面 TVM 最高」——「能表达」与「能部署」是两种通用；
- 收敛趋势：PASM（MLIRPASM 探索）/ TVM（Relax）/ Triton（底层基于 MLIR）三家都向 MLIR 靠，共识是「可组合 dialect 框架 + 各自定义算子语义」；
  PASM 进 MLIR 的代价仍是写独占从语言定律降级为 verifier 约定（呼应上一条）。

### 密集数值计算（气象 / 3D 动力学 / 材料力学 / Fortran / Julia）→ PASM 的适配性
- 适配判断：这类程序的核心特征（数据并行 + 规约 + stencil 邻域 + 时间步推进）正是 PASM 模型的主场——
  `self`/`PARALLEL.OP` 对数据并行、`REDUCE.OP` 对范数/能量归约、`SM→M→算→M→SM` 对 stencil/单元组装、`beat` 对时间步、
  写独占对「下一时刻 = f(当前时刻)」；模型表达层面比 PTX 更贴合并行算法的数学结构；
- 但须区分两层：表达/验证层 PASM 强（结构贴合、可静态验证无竞争、硬件无关）；
  执行/性能层 PTX 当前强（真实内存层次 + nvcc 的 tiling/coalescing + cuBLAS/cuSPARSE/cuFFT 生态）；
- 三个当前短板：
  1. f64 缺失（硬伤）——气象/材料力学几乎必须 double，PASM 现仅 32 位字长；
     待办：必要时启动 f64 相关指令工作（double 字长、f64 算术/比较/转换操作码、PARALLEL/REDUCE 的 F64 位宽）；
  2. memory-bound 与零耗时冲突——这类程序瓶颈是访存带宽/缓存命中，而零耗时假设恰把访存命门抽象掉；
   3. 无内存层次 + 稀疏/不规则访存弱——start/len 地址区间适合密集连续、不适合 CSR/COO；
- 架构澄清（关键）：实现层面的问题（内存层次 / 稀疏 / 访存优化）本就计划交给后端、不进入 IR（呼应 §9 需求声明与后端职责分离）；
  核心问题在于——后端能否从这个 IR 获得必要的应用层信息（数据并行结构、依赖关系、归约语义、性能需求声明、@order_auto 的可重排声明），
  再结合具体机器模型（有限核 / 真实线程 / 内存层次 / 真实延迟）做相应优化；
  即 PASM 的职责是「无损表达并传递应用层信息」，后端的职责是「结合机器模型落地」；
- 结论：PASM 在这类程序上的想象空间不是「更快」，而是「可形式化验证 + 跨硬件可移植 + 时间确定（WCET）的科学计算中间层」；
  兑现前提是补齐 f64，并验证「IR 携带的应用层信息是否足够后端做优化」。

### PASM 后端落地缺口与 IR 信息补充清单
- 核心判断：PASM 当前 IR「结构丰富、意图贫乏」——表达了计算事实（数据流 / beat / 写独占 / @order_auto），
  但缺后端优化所需的「意图层信息」；「交给后端」的决策本身无错，但所依赖的信息契约尚未定义；
- 三个根本问题：
  1. IR 表达「事实」、后端需要「意图」——同样的 cp+OP+cp 可能是 stencil halo 交换或矩阵乘分块累加，
     同样的 REDUCE 可能是精度不敏感的能量范数或精度敏感的残差判定，IR 无从区分；
     标注通道（@/@@）已存在但标准词汇表为空（除 @order_auto、@@cores）；
  2. 性能声明语义悬空——@deadline/@throughput 用逻辑单位（beat 数）表述，后端兑现成墙钟需「每 beat 物理成本」，
     该映射（机器成本模型）既不属 IR 也不天然属后端，是未定义接口的鸡生蛋缺口；
  3. 可验证性信息 ≠ 优化信息——检查器只需布尔判定（有无冲突），优化器需精确结构（依赖图 / 关键路径 / 访存模式 / 活跃区间），
     @order_auto(true) 只告知「可重排」却未给依赖链形状，后端须符号分析重建；
- 待补信息（按优先级）：
  1. f64（硬门槛，另记）；
  2. 标注词汇表（信息契约最小可行集）：访存意图（stride / 局部性 / AoS vs SoA）、依赖与关键路径（@order_auto 升级为可选依赖图）、
     并行度与负载、数值意图（归约精度敏感度 / 允许近似段）；
  3. 机器映射与性能语义契约：核数降级策略（@@cores(N) 映射到有限物理核）、机器成本模型接口（每 beat/访存/同步物理成本归后端）、
     跨 beat 优化合法性（beat 融合 / 软流水条件）；
- 结论：要补的不是更多语法，而是「一套标准标注词汇表 + 一个机器成本模型接口」，才能闭环
  「后端从 IR 获得必要应用层信息 + 结合机器模型优化」；待将来必要时候进行相应提升。

### 工具链建设方向规划（IR 基本稳定后启动）
- 目标：在 PASM IR 基本稳定的前提下，分两个方向建设翻译工具链；
- 方向一（PASM → 目标后端）：编写 PASM 到 x86 / PTX / WASM 的翻译工具，
  把「收紧 PRAM 到真实机器」的设想落地为可运行的编译器后端；
- 方向二（C → PASM）：编写 C 代码到 PASM 的转换工具，打通「高级语言 → PASM 中间层」的前端路径；
- 计划性质：先记入 log，待需要时再启动，当前不排期。

### 引入张量视图层：回应「无张量概念」短板（暂不实施）
- 缘起：log 已两次记录相关短板——「vs TVM/Triton」条目的数据模型对比（PASM 只有 start/len 地址区间、无张量概念），
  以及「后端落地缺口」条目的核心判断（IR 结构丰富、意图贫乏，标注词汇表缺访存意图 stride / 局部性 / AoS vs SoA）；
  张量视图是补齐「意图层信息」的第一块拼图；
- 核心判断（语法糖的正反两面）：
  1. 表达力上是语法糖——PASM 已有 `PARALLEL.OP`（逐元素）+ `REDUCE.OP`（归约）+ start/len 区间，
     张量运算可等价展开为这些原语 + 地址算术，不引入新存储、不引入新计算原语；
  2. 信息保真上不是糖——shape / axis / strides(layout) 一旦降级成一维 buffer 就不可逆，
     后端无法从裸地址运算恢复「这是 matmul / conv / stencil」的结构，也就做不了 tiling / layout 变换 / 算子融合
     （这正是 TVM/Triton 能自动调度的依据）；
- dtype 位置调整：现 dtype 是逐指令位宽签名（BYTE/WORD/DWORD/QWORD/F32），拟提升为附着在视图上的属性，一次声明、多处复用；
- 落地形态：不动 storage（SM/M 仍是一维连续空间），加编译期视图层
  `@tensor A = SM[base=..] shape[..] : f32 layout=..`；操作在视图上带 `axis`（归约轴/广播轴），
  加载期展开落回 cp/OP/PARALLEL/REDUCE；
- 定位：给后端补「意图层」而非加「计算层」，与「PASM 职责 = 表达逻辑 + 声明性能需求 + 提供优化指引」一脉相承；
- 计划：先记入 log，待 IR 信息契约（标注词汇表 + 机器成本模型接口）需要落地时再实施，当前不排期。

---

## 2026-12-17

### 移除动态操作码 `OP[M[cpu,addr]]`
- 不再支持内置的动态操作码 `CPU[k].OP[M[cpu,addr]]`（操作码运行时取自内存），`OP` 仅保留静态操作码 `OP[NAME]`；
- 代码：`impl/pasm.py` 删除 `OPCODE_TABLE` / `op_name_from_code` 及动态解析/执行/检查；`MLIRPASM/` 删除 `OpcodeAttr`、动态解析与检查（ir/parser/checker/interpreter/pasm_dialect）；
- 文档同步：`PASM.ts`、`PASM_spec.md`（删除 4.4 节并重排、@order_auto 前提去「无不确定性」）、可计算性分析、最小图灵完备版骨架、`mlir_pasm_spec.md`（删除 OpcodeAttr 与差异 6）；
- 测试：`impl/test_orderauto.py` 11/11、`MLIRPASM/test_mlir_pasm.py` 11/11、`MLIRPASM/test_interpreter.py` 6/6 全部通过。

### 移除 CPU 内置内存 M（单一共享内存 SM）
- 不再支持 CPU 内置内存 `CPU[k].M[...]`，存储简化为单一共享内存 SM，所有运算直接读写 SM；
- 数据流从 `SM → CPU.M → 计算 → CPU.M → SM` 简化为 `SM → 计算 → SM`；
- 代码：`impl/pasm.py` 与 `MLIRPASM/`（ir/parser/checker/interpreter/pasm_dialect）移除 Region 的 space/cpu 字段、`set CPU[k].M`、`rd_cpu`/`wr_cpu`/`cpu_m`；
- 文档同步：`bnf/PASM.bnf`、`PASM.ts`、`PASM_spec.md`、最小图灵完备版骨架、可计算性分析、`Philosophy.md`、`mlir_pasm_spec.md`；
- 测试：`impl/test_orderauto.py`、`MLIRPASM/test_mlir_pasm.py`、`MLIRPASM/test_interpreter.py` 全部通过。

---

## 2026-12-19

### 移除 CPU[k] 指令前缀（收尾：示例 / 测试 / 文法 / 规范同步）
- 移除 CPU 内置内存 M 后，解析器已改为无核号前缀的指令形式 `OP[...]` / `PARALLEL.OP[...]` / `REDUCE.OP[...]`，
  核号仅通过 `self` 地址偏移（`start=基址+self`）表达；
- 但示例 / 测试 / 文法 / 规范仍残留 `CPU[k].` 前缀，导致 `unknown stmt CPU` 解析失败；
- 收尾：`impl/example.pasm`、`impl/example_orderauto.pasm`、`impl/test_orderauto.py` 去 `CPU[k].` 前缀，
  `impl/pasm.py` 文件头 docstring 同步；
- 文档同步：`bnf/PASM.bnf`（op/parallel/reduce 去 CPU 前缀、删 `<cpu>` 规则）、`PASM_spec.md`、`PASM.ts`；
- 测试：`impl/test_orderauto.py` 11/11、`impl/example.pasm`、`impl/example_orderauto.pasm` 正常运行。

### 实现 note1 的 issue01-03 与 delay（位宽签名 / 宏指令 / SubBeat / delay）
- 设计文档 `notes/note2.md` 落地，四个 issue 方向经评审确认；
- issue01 位宽签名：`OP[op(w1,w2->wo)]` / `OP[op(win->wo)]` 可选签名，缺省 DWORD/F32，
  执行按位宽 mask；`impl/test_width.py` 6/6；
- issue02 宏指令：`@block` 语义统一改称「宏指令」（spec §4.8），in/out 存储区 + 纯度检查不变；
- issue03 SubBeat 三分：`beat { compute{} copy{} io{} }`，写独占检查下放到子块、跨子块允许多次写；
  `impl/test_subbeat.py` 5/5；控制流属 compute 阶段；
- issue04（部分）delay：`delay <uint32> ps` 声明相邻 beat 起始时间间隔，`impl/test_delay.py` 通过；
- 文档同步：`bnf/PASM.bnf`（op-sig / beat-item / delay-decl）、`PASM_spec.md`（§4.3 位宽、§7.1 SubBeat、§7.2 delay）；
- 待办：issue04 链接器（多文件合并 + `@private` 地址重算 + 时间偏移），存储区方案待评审后实现；节拍融合仍 TODO。

### `@block` 改名 `@macro` + 实现 `@private` 私有临时区
- 关键字 `@block` 改名 `@macro`，含义与处理方式不变；
- 实现 `@private name = size`：宏体可声明私有临时区（既读又写），每次宏调用展开时从高地址区
  （`PRIVATE_BASE`）递增分配独立地址，不同调用互不冲突；
- 纯度检查豁免私有区（既非 in 也非 out，可读写）；
- 用例：`sample/matmul_macro.pasm` 用 `@macro dot` + `@private prod` 封装完整「乘+归约」点积；
- 文档同步：`bnf/PASM.bnf`（block-def 改 @macro + private-decl）、`PASM_spec.md`（§4.8）、
  `Philosophy.md`、`note2.md`、`linker.py` unparse。

---

## 2026-12-20

### beat 改名 CSU + 删除 delay/delta_t + 服务契约 @task_tick_count
- 概念重构：`beat`（节拍）改名 **CSU（Compute-Service-Unit，计算服务单元）**——CSU 是服务，有服务契约；
- 删除 `delay` 指令与 `delta_t` 声明，时间基准收敛为**一个时隙 = 一个基准时钟节拍 = 1ps（暂定）**；
- 新增服务契约标注 **`@task_tick_count(N)`**：标记 CSU 完成服务的时间（`task_period` = N 个时隙，缺省 1），
  并隐含输入 / 输出时隙——输入在 task_period 的第一个时隙完成，输出在最后一个时隙完成；
- 代码：`impl/pasm.py`（`Beat`→`CSU`、删 `DeltaT`/`delays`/`parse_delay`/`parse_delta_t`、
  新增 `CSU.task_tick_count` / `CSU.task_period()` / `SLOT_PS`）、`impl/linker.py`（删 delay 输出，
  `time_offset` 改为叠加到模块第一个 CSU 的 task_tick_count）；
- 测试：`test_delay.py` 改为 `test_csu.py`，`test_subbeat.py`/`test_orderauto.py`/`test_width.py` 同步 csu；
- 文档同步：`bnf/PASM.bnf`（csu-def / 服务契约注释）、`PASM_spec.md`（§2/§7）、`PASM.ts`、
  `Philosophy.md`（决策 5/6/7/8）、`MLIRPASM/`（parser/checker/dialect/interpreter/test/spec）；
- 测试：`impl/` 4 个测试 + `MLIRPASM/` 2 个测试 + `example.pasm` + 链接器合并 全部通过。

### CSU 后置标注 @start_at_offset + note1 issue05/06 收尾
- 新增**后置标注 `@start_at_offset(M)`**：紧跟 CSU 的 `}` 之后，声明该 CSU 的起始时间偏移 M 个时隙（缺省 0）；
  与 `@task_tick_count(N)`（服务时长）正交——一个定「多长」，一个定「何时起」；
- 链接器 `time_offset` 语义从「叠加 task_tick_count」改为「设置模块第一个 CSU 的 start_at_offset」；
- 代码：`impl/pasm.py`（`CSU.start_at_offset` / `CSU.start_offset()` / parse_csu 后置标注解析，
  修复 `f"b{idx}"`→`f"csu{idx}"` 遗留）、`impl/linker.py`（unparse 输出后置标注）；
- issue05 收尾：新建 `doc/character.md`，逐条阐述指令交换性 / 结合性 / 单位元 / 溢出 / NaN 语义；
- issue06 收尾：`impl/pasm.py` 新增 `analyze_complexity` / `analyze_compactness` / `min_csu_period`，
  测试 `impl/test_analysis.py`；
- 文档同步：`bnf/PASM.bnf`（csu-def 后置标注）、`PASM_spec.md`（§7.3 / §11）、`Philosophy.md`（决策 7）；
- 测试：`impl/` 6 个测试 + `MLIRPASM/` 2 个测试 + 链接器合并 全部通过。

### CSU 服务契约接口 in/out 存储块声明
- 新增 CSU 的 **`in` / `out` 声明**：显式列出服务消费（输入）/ 产出（输出）的 SM 存储块，
  把 §7.2 里「输入 @ 时隙 1、输出 @ 时隙 N」的隐含接口落实为显式存储块列表（对齐 note1 issue02/04）；
- 代码：`impl/pasm.py`（`CSU.inputs` / `CSU.outputs` / `_parse_csu_statements` 解析 in/out）、
  `impl/linker.py`（unparse 输出 in/out、`relocate_program` 重定位 in/out 地址）；
- 测试：`test_csu.py` 追加 in/out 解析 / +self / 链接往返 / 重定位 用例；
- 文档同步：`bnf/PASM.bnf`（csu-item 增 in/out）、`PASM_spec.md`（§7.4）。

### MLIRPASM 平行实现同步至与 impl/pasm.py 一致
- 补齐 `MLIRPASM/` 与主实现的语言特性差距（承接上一节 in/out 待办，并顺带补上此前未同步的项）：
  去 `CPU[k]` 前缀、OP 位宽签名 `OP[op(w1,w2->wo)]` / `OP[op(win->wo)]`、`@block` 改名 `@macro`、
  `@private` 私有临时区、`compute/copy/io` 三个子块、`in/out` 存储块声明；
- `parser.py`：`parse_op_family` / `parse_cpu` 删除，`parse_op_tail` 增可选位宽签名，
  `parse_csu` 三分子块 + in/out，`parse_block`→`parse_macro` + `@private`；
- `pasm_dialect.py`：`pasm.csu` 建模为三个 region（compute/copy/io），`pasm.macro` 增 `privates`，
  `write_sm_region` 豁免原子/同步/控制流/宏调用，新增 `csu_units` / `macro_ops`；
- `checker.py`：写独占 / `@order_auto` 下放到子块内，`@macro` 纯度检查私有区豁免；
- `interpreter.py`：子块按 compute→copy→io 顺序执行、位宽签名 mask、`@private` 分配独立地址；
  `run_src` 改两阶段检查（展开前宏纯度、展开后写独占 + order_auto），对齐 `impl/pasm.py` 的 `load()`；
- 测试：`test_mlir_pasm.py` 17/17、`test_interpreter.py` 10/10 通过；
  `MLIRPASM/interpreter.py` 跑 `impl/example.pasm` / `example_orderauto.pasm` / `sample/matmul_macro.pasm`
  输出与 `impl/pasm.py` 逐字节一致。

---

## 2026-12-25

### note3 落地：TB/MB 时空重构 + Go 工具链（cc/emulator）

- 依据 `notes/note3.md`（TB/MB 重构 + Go 工具链）与 `notes/note4.md`（落地设计）实现 Go 工具链 MVP；
- 语言模型变化：`TB[start=t,len=n]`（τ=1ns，读上升沿/写下降沿/`len=0` 零时）**取代** CSU/时隙/compute-copy-io 子块；
  `MB`（字节寻址，`len` 隐含位宽 1/2/4/8 字节）**取代** SM（32 位字寻址）；
  指令改 `OP[op] IN MB... OUT MB...` 显式 IN/OUT，`cp IN .. OUT ..`、`set <const> OUT ..`；
- 执行语义形式化：读时刻 `r=start`、提交时刻 `c=start+len`，读到的值 =「`c ≤ r` 的写中最新者」——
  该规则统一「零时串行链可见（c=r）」与「同 TB 并行读旧值（c>r）」，是 emulator 的确定性模型；
- 写独占时空化：同一提交时刻写重叠区间 → 冲突（取代旧「每子块单写」）；
- spec/impl 双格式：`@@spec` 声明宏签名（OP + IN/OUT 位宽 + TB len），impl 提供 body，cc 校验一致性；
- 宏调用镜像签名：`@name IN MB[...] ... OUT MB[...]`，实参按 IN/OUT 顺序绑定符号参数，`@private` 分配独立地址；
- Go 实现：`go/internal/pasm`（token/lexer/ast/parser/expand/checker/emulator/unparse）、
  `go/cmd/cc`（check + link）、`go/cmd/emulator`（仿真）；`go test` 全绿，示例 add/scale.spec-impl/macro_main+lib 端到端跑通；
- MVP 暂缓（note4 §6）：PARALLEL/REDUCE/self/控制流/原子同步/order_auto/时空对齐链接；
- 旧 Python `impl/`、`MLIRPASM/` 保留为旧版对照，未改动。

### 补齐暂缓特性 + f64 + 大范围机动 + Python 逐步废弃

- 开发哲学新增「大范围机动」：目标明确则全力纵深、不明确则广泛探索（`Philosophy.md` §9）；
- Python `impl/`、`MLIRPASM/` 标记**逐步废弃**（各加 `DEPRECATED.md` + README 横幅），不再新增特性，后续移除；
- Go 工具链补齐暂缓特性：**f64**（`len=8` 浮点算术/比较/转换）、**PARALLEL.OP/REDUCE.OP**（元素宽 = len/count）、
  **self/@@cores**（`MB[start=base+self]` 展开为核 0..N-1）、**控制流** JMP/BEZ/BNEZ/HALT、**原子/同步** FAA/CAS/BARRIER、
  **@order_auto**（文件级 + RAW-only 检查）、**跨文件时空对齐链接**（`cc link -f PASMfile`，time_offset/addr_offset）；
- **emulator 执行模型改为 PC 序**（控制流改程序计数器），TB 提供读时刻 r=start / 提交时刻 c=start+len 的数据可见性；
- **写独占规则修订**：仅在「同在非零时间块（len>0）且同一提交时刻写重叠」时判同时写冲突——len=0 是伪零时串行、
  重复写为顺序复用（循环合法性的前提）；
- **时空对齐链接在 TB 模型下退化**为「加时间/地址偏移 + 拼接」——note2 矛盾 3（CSU 序列拼接语义错误）随之化解；
- 测试全绿；示例 add / scale(spec/impl) / loop / link（PASMfile）端到端跑通。