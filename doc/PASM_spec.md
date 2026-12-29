# PASM —— 并行汇编语言规范（TB/MB 时空模型）

> 本文件是 PASM **当前语言模型**（TB/MB 时空模型）的权威规范，承接 `notes/note3.md`（需求）与
> `notes/note4.md`（落地设计）。可运行实现见 `go/`（`cc` 检查+链接、`emulator` 仿真）。
> 旧版（CSU/SM 字寻址模型）规范见 [PASM_spec_v2.md](PASM_spec_v2.md)，对应已逐步废弃的 `impl/`、`MLIRPASM/`。
>
> 本版相对 note4 的关键修订：
> 1. **操作数位宽不再由 MB 的 `len` 隐含**，改由操作码名的位宽后缀（`ADD.BYTE` / `ADD.WORD` / `FADD.F64`）显式给出；
> 2. 每条指令统一为「**一个输入 MB + 一个输出 MB**」，由**视图（view）**把 MB 切分成命名操作数/结果；
> 3. **所有指令都以 `@atom`（内置）或 `@macro`（宏）声明接口**。

## 1. 定位

PASM（Parallel ASseMbly）是一种**定制的并行汇编语言**，用作「高级语言 → PASM → 真机 / LLM / WASM」的**中间层**。
它把**上层软件设计**与**底层虚拟机 / 硬件设计**分隔开，让两者独立进化、自动获益——上层代码无需改写即可从新的
硬件设计中受益，底层实现可自由替换。

核心价值主张不是「跑得更快」，而是**可形式化验证 + 硬件无关 + 时间确定**：

- **写独占（CREW）是语言定律**，不是工具约定——你写不出违反写独占的程序；
- **显式数据流** `MB → 计算 → MB`，无私有内存、无隐式别名；
- **纯函数宏（`@macro`）**，隔离性可静态检查；
- **时间显式化为时间块（TB）**，落在整数时间网格上，WCET 可静态分析。

## 2. 机器模型

PASM 描述一台「**共享内存 + 时间轴**」构成的抽象机器：

- **共享内存**：连续字节地址空间，容量无上限。
- **时间轴**：全局时间轴，单位时间周期 **τ = 1ns**；所有时序落在整数 τ 网格上。
- **核**：数量无上限，通过 `self` 地址偏移表达数据并行（见 §4.9）。

### 2.1 时间块 TB（TIMEBLOCK）

- `TB[start=t, len=n]`：从 t 开始、持续 n 个 τ 的**连续时间块**；t、n 为非负整数。
- **读时刻**：指令在时间块起点 t 的**上升沿**读入 IN 数据（瞬时）。
- **写时刻**：指令在时间块终点 t+n 的**下降沿**写出 OUT 数据（瞬时）。
- `TB[start=t, len=0]`：**零时指令**——只有起点、无持续，读写都在 t 瞬时完成。
- TB 可省略，缺省 `TB[start=0, len=0]`。

### 2.2 内存块 MB（MEMORYBLOCK）

- 单位空间 = **1 字节（8bit）**；`MB[start=a, len=n]` 是起始字节地址 a、长度 n 字节的**连续内存块**。
- `len` **只是字节计数，不含任何类型/位宽语义**——它不暗示「一个操作数有多宽」。
- 连续性假设：内存块必须连续（简化指令；可能的性能损失属后端问题，不在 IR 表达）。

### 2.3 伪零时假设与执行语义

**伪零时假设**：单条指令的读、计算、写实际耗时 ≈ 0（相对 τ 可忽略，但非严格 0）。
**推论**：任意多条指令**串行**执行总耗时仍为 0；只有把指令放进 `len>0` 的时间块，其耗时才非 0。

**形式化执行语义**（`emulator` 的确定性模型）：

- 程序是展开后的具体指令列表，按**程序序（PC）**执行；控制流（`JMP`/`BEZ`/`BNEZ`/`HALT`）改 PC。
- 每条指令 I：读时刻 `r(I)=start`，提交（写）时刻 `c(I)=start+len`（`len=0` 时 `c=start`）。
- **值可见性**：I 读地址 a 得到的值 = 所有「`c(J) ≤ r(I)` 且写 a」的指令 J 中 `c` 最大者；未初始化地址读为 0。
- `len=0` 的写立即生效（伪零时串行）；`len>0` 的写延迟到 `c` 提交（读前先提交所有 `c ≤ r` 的延迟写）。

该规则统一两类情形：

- **零时串行链**：A(len=0) 写 → B(len=0) 读，`c(A)=r(B)`，B 看到 A 的新值（串行序成立）；
- **同 TB 并行**：A、B 同 `start` 且 `len>0`，`c(A)>r(B)`，B 读不到 A 的写（读旧值，对应「写入瞬间不可读」）。

> 已知简化：循环复用同一绝对 TB（时间不随迭代推进）。零时（len=0）循环即普通串行语义、结果正确；
> `len>0` 循环的时间推进语义待后续精化（见 note4 §9.4）。

### 2.4 写独占（CREW）

- **规则**：同在**非零时间块**（`len>0`）且**同一提交时刻**，两条指令写重叠 MB 区间 → `cc` 静态检查报错。
- **依据**：`len=0` 是「伪零时串行」——按程序序执行、写瞬时，重复写是**顺序复用**而非同时写；
  只有 `len>0` 的并行写重叠才是真正的「同时写冲突」。
- 原子原语（`FAA`/`CAS`）、同步（`BARRIER`）与控制流豁免于该检查。

### 2.5 数据类型与位宽后缀

- **标量类型**（同时是操作码的位宽后缀）：
  - 整数：`BYTE`(8) / `WORD`(16) / `DWORD`(32) / `QWORD`(64)，无符号，模 2^w 回绕；
  - 浮点：`F32`(32) / `F64`(64)，IEEE 754；
  - `FLAG`(8)：0/1 布尔结果位（仅作**结果槽**类型，不作操作码后缀）。
- **操作码名带位宽后缀**：`ADD.BYTE` / `ADD.WORD` / `ADD.DWORD` / `ADD.QWORD`，
  `FADD.F32` / `FADD.F64` 等。操作数位宽**只由操作码名决定**，与 MB 的 `len` 无关。
- 整数与浮点是不同的操作码族：整数加 `ADD.*`，浮点加 `FADD.*`。位宽语义（溢出/交换/结合/单位元/NaN）见 `character.md`。

### 2.6 视图 view（内存块的类型化切分）

MB 是「无类型的连续字节」。操作数如何从这些字节中切分出来，由**视图（view）**解释：

```
view [ a:BYTE, b:DWORD, f:F32 ]
```

- 视图是**按声明顺序连续排布**的命名槽列表：上例 `a` 在偏移 0（1 字节）、`b` 在偏移 1（4 字节）、
  `f` 在偏移 5（4 字节），共 9 字节。
- 槽宽由类型决定，**无需显式偏移**；槽位连续、无空洞。
- **视图总宽 = 各槽宽之和 = 所属 MB 的 `len`**。即：给定视图，MB 的长度唯一确定——指令的 MB 长度不是
  自由变量，而是由指令原型的视图推导出来的。
- 数组槽（`PARALLEL`/`REDUCE` 用）：`name:type[count]`，如 `a:DWORD[4]` 表示 4 个 DWORD。
- 一个槽名是一个**子 MB 引用**：`MB[a]` 指向槽 `a` 的字节范围（见 §4.10 宏体内引用）。

### 2.7 指令接口：`@atom` 与 `@macro`

**每条指令都有一个接口（原型，prototype）**——输入视图、输出视图与时间长度。指令按实现方式分两类，用不同标注声明：

```
@atom  ADD.DWORD IN view[a:DWORD, b:DWORD] OUT view[sum:DWORD, ovf:FLAG]       ; 内置（无 body）
@macro scale     IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0] { ... } ; 宏（有 body）
```

- **`@atom`**：**内置指令**——语言/目标预定义的原子操作，无 body；其原型由语言预定义（见 §4.4 表）。
- **`@macro`**：**宏指令**——非内置、由用户用指令序列定义，有 body（见 §4.10、§7）。
- 二者共用同一签名语法：指令名 + `IN view[...]`（输入视图）+ `OUT view[...]`（输出视图）+ 可选 `TB[len=n]`。
- 输入视图把**唯一的输入 MB** 切分成命名操作数；输出视图把**唯一的输出 MB** 切分成命名结果。
  这正是「ADD 的输入含操作数 1、操作数 2，输出含和、溢出标志」的表达方式。
- 指令执行时读一个输入 MB、写一个输出 MB；MB 长度由原型的视图唯一确定，不可由 `len` 另行指定。

## 3. 数据流

基本运算方式是核直接读写共享内存并计算：

```
输入 MB --(IN 视图切分)--> 计算 -->(OUT 视图组装)--> 输出 MB
```

即：核读一个输入 MB，按指令原型的 IN 视图把它切分成操作数，计算，再按 OUT 视图把结果组装进输出 MB 写回。

## 4. 指令

每条指令形如 `[ TB ] <核心语句>`；TB 缺省为零时。操作数用显式 `IN ... OUT ...` 子句表达读写方向，
`IN` / `OUT` 各为**一个** MB。

### 4.1 常量写入 `set.<t>`

```
TB[start=10,len=1] set.DWORD 0x2A OUT MB[start=2048,len=4]
```

把常量写入 OUT MB。`set` 带类型后缀（`set.BYTE` / `set.WORD` / `set.DWORD` / `set.QWORD` / `set.F32` / `set.F64`），
常量按该类型编码为字节位模式；浮点字面量用 `set.F32` / `set.F64`。OUT MB 长度 = 类型宽度。

### 4.2 数据搬运 `cp`

```
cp IN MB[start=1024,len=16] OUT MB[start=2048,len=16]
```

把源 MB 逐字节拷到目标 MB（`len` 相等）。`cp` 是唯一按**原始字节块**工作的指令，无类型视图——其原型为
`@atom cp IN view[src:BYTE[n]] OUT view[dst:BYTE[n]]`（`n` = `len`）。

### 4.3 标量运算 `<op>.<t>`

```
ADD.DWORD IN MB[start=1024,len=8] OUT MB[start=2048,len=5]   ; 二元：a+b → sum+ovf
NOT.WORD  IN MB[start=1024,len=2] OUT MB[start=2048,len=2]   ; 一元
```

- 每条指令**一个输入 MB、一个输出 MB**；操作数/结果由原型视图切分（§2.6–2.7）。
- 输入 MB 长度 = IN 视图总宽，输出 MB 长度 = OUT 视图总宽。上例 `ADD.DWORD`：IN 8 字节（`a:DWORD`+`b:DWORD`），
  OUT 5 字节（`sum:DWORD`+`ovf:FLAG`）。
- 一元运算采用「一输入一输出」的二元形式，输入输出空间分离（in-place 重叠即报错）。
- 完整操作码与原型见 §4.4。

### 4.4 内置指令原型表

设 `w ∈ {BYTE, WORD, DWORD, QWORD}`（整数），`f ∈ {F32, F64}`（浮点）。下表是语言**预定义**的内置指令原型——
每条即一条 `@atom` 声明（无 body；`a`/`b`/`r` 为槽名，`ovf` 为溢出/异常标志槽）。

整数二元算术（结果 + 溢出标志）：

    ADD.w  IN view[a:w, b:w] OUT view[sum:w, ovf:FLAG]
    SUB.w  IN view[a:w, b:w] OUT view[dif:w, ovf:FLAG]
    MUL.w  IN view[a:w, b:w] OUT view[prod:w, ovf:FLAG]   ; ovf=高半部非零
    DIV.w  IN view[a:w, b:w] OUT view[quo:w, ovf:FLAG]    ; ovf=除零
    MOD.w  IN view[a:w, b:w] OUT view[rem:w, ovf:FLAG]    ; ovf=除零

整数位/逻辑/移位/极值（无标志）：

    AND.w  OR.w  XOR.w  SHL.w  SHR.w  MIN.w  MAX.w
        IN view[a:w, b:w] OUT view[r:w]

整数比较（结果 = FLAG）：

    LT.w  LE.w  GT.w  GE.w  EQ.w  NE.w
        IN view[a:w, b:w] OUT view[r:FLAG]                ; 真=1 假=0

整数一元：

    NOT.w  NEG.w  ABS.w  POPC.w  CLZ.w
        IN view[a:w] OUT view[r:w]

浮点算术（IEEE，无溢出标志——NaN / ±∞ 在带内表示）：

    FADD.f  FSUB.f  FMUL.f  FDIV.f  FMIN.f  FMAX.f
        IN view[a:f, b:f] OUT view[r:f]

浮点比较（结果 = FLAG）：

    FEQ.f  FNE.f  FLT.f  FLE.f  FGT.f  FGE.f
        IN view[a:f, b:f] OUT view[r:FLAG]                ; NaN 均判假

转换（跨类型，操作码名带「源→目标」两位宽）：

    ITOF.DWORD.F32  IN view[a:DWORD] OUT view[r:F32]      ; 有符号整数 → 浮点
    ITOF.DWORD.F64  IN view[a:DWORD] OUT view[r:F64]
    ITOF.QWORD.F64  IN view[a:QWORD] OUT view[r:F64]
    FTOI.F32.DWORD  IN view[a:F32]   OUT view[r:DWORD]    ; 浮点 → 有符号整数（向零截断）
    FTOI.F64.DWORD  IN view[a:F64]   OUT view[r:DWORD]
    FTOI.F64.QWORD  IN view[a:F64]   OUT view[r:QWORD]

常量 / 搬运：

    set.BYTE  set.WORD  set.DWORD  set.QWORD  set.F32  set.F64
        OUT view[dst:t]                                   ; t 为对应类型
    cp  IN view[src:BYTE[n]] OUT view[dst:BYTE[n]]        ; n=len，逐字节

- 整数加减乘按模 2^w 回绕，`ovf` 表示是否发生进位/溢出（`MUL` 的高半部非零即 `ovf=1`）；
  `DIV`/`MOD` 除零时结果 = 0 且 `ovf=1`，其余情况 `ovf=0`。
- `SHL`/`SHR` 移位量按操作数位宽掩码（`b & (w-1)`）。

### 4.5 并行运算 `PARALLEL.OP`

```
PARALLEL.OP[ADD.DWORD] IN MB[start=1024,len=16] OUT MB[start=2048,len=8]
```

对 N 个元素做逐元素运算。原型用**数组槽**：

    @atom PARALLEL.OP[ADD.DWORD] IN view[a:DWORD[N], b:DWORD[N]] OUT view[c:DWORD[N]]

- 输入 MB 把两个数组 `a[N]`、`b[N]` 顺序拼在同一块里；输出 MB 是结果数组 `c[N]`。
- 元素个数 N 由 MB 长度与视图推导（上例 IN len=16 = 2×N×4 → N=2），无需单独 `count`。
- 这些元素可并行执行。

### 4.6 归约运算 `REDUCE.OP`

```
REDUCE.OP[SUM.DWORD] IN MB[start=1024,len=16] OUT MB[start=2048,len=9]
```

    @atom REDUCE.OP[SUM.DWORD] IN view[a:DWORD[N]] OUT view[sum:QWORD, ovf:FLAG]

- 把 N 个元素归约为一个标量写入输出 MB。操作码后缀给**元素宽**，**累加器宽由 OUT 视图槽决定**
  （可加宽避免溢出，上例 4 字节元素 → 8 字节累加器）。
- `init` 省略时按算子取单位元（见 `character.md`）。算子：`SUM/PROD/MIN/MAX/AND/OR/XOR`（整数）与
  `FSUM/FPROD/FMIN/FMAX`（浮点，要求元素宽 == 累加器宽）。
- 可交换可结合算子可做树形并行归约；emulator 以顺序归约模拟，语义一致（浮点归约仅数值近似等价）。

### 4.7 控制流

- `JMP label`：无条件跳转（程序内）；
- `BEZ.<t> MB label` / `BNEZ.<t> MB label`：读 MB 标量（类型 `t`），为 0 / 非 0 则跳转；
- `HALT`：停机；
- 标签 `label:` 标记程序位置（顶层）。

    @atom BEZ.<t>   IN view[cond:t]
    @atom BNEZ.<t>  IN view[cond:t]

```
loop:
    BNEZ.DWORD MB[start=0,len=4] done
    ...
    JMP loop
done:
    HALT
```

### 4.8 原子与同步

- `FAA.<t> MB MB`：原子加——`a ← a + b`（原址读写）；
- `CAS.<t> MB MB MB`：原子比较交换——`a == b` 时 `a ← c`；
- `BARRIER`：同步点。

`FAA`/`CAS` 是唯一的「读改写」原语（in-place），豁免于读/写分离与写独占检查。

### 4.9 数据并行 `self` / `@@cores`

用 `@@cores(N)` 声明核数；`self` 表示「当前核号」，让一条指令在 N 个核上各执行一份：

```
@@cores(4)
TB[start=0,len=0] ADD.DWORD IN MB[start=100+self,len=8] OUT MB[start=300+self,len=5]
```

- `+self` 只出现在地址表达式 `MB[start=基址+self, ...]` 中，让每个核读写自己的数据；
- 加载期把含 self 的指令展开为核 0..N-1 各一份（地址 +k），再做写独占与 @order_auto 检查。

### 4.10 宏指令 `@macro`

宏是「从一个内存块到另一个内存块」的**纯函数**。**非内置的指令都声明为 `@macro`**，签名与实现合一：

```
@macro add_dword IN view[a:DWORD, b:DWORD] OUT view[sum:DWORD, ovf:FLAG] TB[len=0] {
    TB[start=0,len=0] ADD.DWORD IN MB[IN] OUT MB[OUT]
}
```

- `@macro name <签名> { body }`：签名（IN 视图 / OUT 视图 / TB）声明符号接口，body 提供实现；
- 无 `{ body }` 的 `@macro name <签名>` 是 spec 接口声明（见 §7）。

宏体内 MB 引用规则：

- `MB[IN]` / `MB[OUT]`：**保留名**，指宏的整个输入 / 输出 MB；
- `MB[slot]`（`slot` 为 IN/OUT 视图的槽名，如 `MB[a]` / `MB[sum]`）：该槽的字节范围（子 MB）；
- **私有临时区** `@private name = view[...]`：宏体私有存储（既读又写），每次调用展开分配独立地址；
  用 `MB[name]` 引用整块、`MB[name.slot]` 引用其槽。

例（输出视图与实现指令的输出视图不同，用投影选出结果槽）：

```
@macro scale IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private full = view[prod:DWORD, ovf:FLAG]
    TB[start=0,len=0] MUL.DWORD IN MB[IN] OUT MB[full]
    TB[start=0,len=0] cp IN MB[full.prod] OUT MB[OUT]
}
```

- **调用（镜像接口）**：`@name IN MB[...] OUT MB[...]`，实参按 IN/OUT 绑定到宏的输入/输出 MB：

    ```
    TB[start=10,len=1] @add_dword IN MB[start=100,len=8] OUT MB[start=300,len=5]
    ```

- **宏纯度规则**（cc 静态检查）：
  1. 只读 `IN`（及其槽），只写 `OUT`（及其槽）与私有区；
  2. 禁止硬编码全局 MB 地址（body 内 MB 只引用 `IN`/`OUT`、视图槽名或 `@private`）；
  3. body 内不允许控制流 / 原子 / 同步指令。

### 4.11 加载期检查

`cc` 加载期做以下静态检查（违反即报错）：

1. **语法/视图**：`start`/`len` 非负；指令 MB 长度必须等于原型的视图总宽（IN / OUT 分别校验）；
   `PARALLEL`/`REDUCE` 的元素数 N 由视图与 `len` 推导且必须整除；
2. **宏纯度**：§4.10 三条规则；
3. **写独占**：§2.4；
4. **一元 in-place**：一元 `<op>.<t>` 输入与输出重叠 → 报错（保证「只写一次 / 读写错开」不被绕过）；
5. **@order_auto**（若声明）：§5.3；
6. **spec/impl 一致性**：§7。

## 5. 标注语法

- `@name(args)`：指令级标注（修饰单条指令）。
- `@@name(args)`：文件级标注（修饰整个文件）。

仿真器默认忽略标注（不改语义），`cc` 读取特定标注做检查。注意：`@atom` / `@macro` 是**接口声明**
（见 §2.7、§4.10、§7），不是可忽略的优化标注——它们是指令的正式接口，cc 据此做一致性检查。

### 5.1 `@@spec`

标记该文件为 **spec（接口声明）**——见 §7。

### 5.2 `@@cores(N)`

声明核数，供 `self` 数据并行展开（见 §4.9）。

### 5.3 `@@order_auto`

`@@order_auto`（或 `@@order_auto(true)`）声明整个程序的时序可自动推导。cc 校验其前提：

1. 无控制流（`JMP`/`BEZ`/`BNEZ`/`HALT`）、无同步与原子（`BARRIER`/`FAA`/`CAS`）；
2. 依赖仅允许 **RAW**（前写后读）；禁止 in-place、WAW（写后写）、WAR（读后写）。

## 6. 注释

`;` 之后到行尾为注释。

## 7. spec / impl 双格式

PASM 文件分 **spec** 与 **impl** 两种：

- **spec 文件**（`@@spec`）：只含一组 `@macro` 签名（接口契约，无 body），声明「做什么」；
- **impl 文件**：提供同名同视图的 `@macro` 签名 + body，是「怎么做」；
- **cc 校验**：对每个 spec `@macro`，impl 中存在同名且视图一致的 `@macro`（带 body），且 body 通过纯度检查。
  （`@atom` 是内置接口，无 body，不参与 spec/impl 匹配。）

```
; scale.spec
@@spec
@macro scale IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0]

; scale.impl
@macro scale IN view[a:DWORD, k:DWORD] OUT view[c:DWORD] TB[len=0] {
    @private full = view[prod:DWORD, ovf:FLAG]
    TB[start=0,len=0] MUL.DWORD IN MB[IN] OUT MB[full]
    TB[start=0,len=0] cp IN MB[full.prod] OUT MB[OUT]
}
```

## 8. 链接（时空对齐）

跨文件合并用独立的 **PASMfile**（Makefile 风格）描述，链接信息不进 PASM 源码：

```
main = main.pasm
output = merged.pasm

[module lib1.pasm]
time_offset = 1500
addr_offset = 0x10000
```

- `main`：主文件；`output`：输出文件。
- 每个 `[module f.pasm]` 节：`time_offset`（模块 TB 起始时间的整体偏移）、`addr_offset`（模块 MB 地址的整体偏移）。
- 链接 = 对每个模块加时间/地址偏移，合并顶层语句、宏定义、标签（重名冲突检测）；写独占检查在合并后的统一时空上做。
- TB 模型下「时空对齐」就是「加偏移 + 拼接」——时间已显式，无需 CSU 序列对齐（旧模型的核心难题，note2 矛盾 3）。
- 纯宏库（无顶层语句）可省略偏移（缺省 0），等价于宏合并。

## 9. 工具链

- **`cc`**（编译器前端：检查 + 链接）：
  - `cc check <file.pasm>...`：语法/视图/纯度/写独占/@order_auto/spec-impl 一致性检查；
  - `cc link <main.pasm> <lib.pasm>... -o <out.pasm>`：宏合并链接；
  - `cc link -f <PASMfile>`：跨文件时空对齐链接。
- **`emulator`**（仿真器）：`emulator <file.pasm>`，按 §2.3 执行语义仿真，打印停机状态与非零内存内容。

实现位于 `go/`（Go 1.27+），编译产物为两个小二进制，启动快、迭代快。

## 10. 计算模型与图灵完备性

PASM ≈ 「共享内存 PRAM」：共享内存无限等价于无限磁带；
`set.<t>` / `cp` / `<op>.<t>` + `JMP` / `BEZ` / `BNEZ` 使其图灵完备；`self` 数据并行 + 显式 TB 时间轴自然表达
SIMD / MIMD / 消息传递 / 数据并行，并保留时间确定性。

## 11. 性能模型：需求声明与后端职责

执行时间不为 0 是客观事实，但 PASM 不把具体机器的时钟、存储容量、访存延迟等性质编码进 IR（否则损害可移植性）。
性能问题分两面，各自归属：

- **应用侧（需求面）**：应用声明「需要在多久内完成某个计算」——截止时间、吞吐、延迟等性能需求，通过标注表达；
  性能需求以**逻辑单位**（τ 数 / 逻辑操作数）表述，由后端映射到具体机器的墙钟时间。
- **机器侧（实现面）**：虚拟机 / 裸机执行指令必有时间、存储必有上限。这些具体性质交由**后端**解决——
  后端可重构汇编代码（存储不足时复用 / 倒换空间）、对计算做调度与负载均布，在有限主频与核数下尽量满足性能需求。

因此 PASM 的职责是：**表达逻辑 + 显式时间（TB）+ 声明性能需求 + 通过标注给后端提供优化指引或限制**，
而不引入具体机器的限制。「伪零时假设」作为 IR 层逻辑时序简化予以保留；真实时间与成本模型归后端。

## 12. 分析工具与指令性质

- **指令性质**（`doc/character.md`）：逐条阐述操作码的交换性 / 结合性 / 单位元 / 溢出 / NaN 语义，
  支撑代码变换等价性论证（随位宽后缀模型同步更新）。
- **分析工具**（空间 / 计算 / 交换复杂度、紧致性、最短周期）：旧 Python 版在 `impl/pasm.py`（已废弃），
  待迁移到 Go 工具链。
