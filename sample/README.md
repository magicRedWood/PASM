# sample 样例

## matmul.pasm —— 矩阵乘法（2×2，手动展开）

完整展示 PASM 的矩阵乘法写法：

- 行主序布局，`PARALLEL.OP[MUL]` 逐元素乘 + `REDUCE.OP[SUM]` 归约求点积；
- 展示 PASM 的一个固有特点：只支持**连续区间**访存，B 矩阵的列是 stride 访问，
  需先用 `cp` 显式「收集」到连续区再算。

运行：

```console
python impl/pasm.py sample/matmul.pasm
```

期望输出 `C[20..23] = [19, 22, 43, 50]`（即 `[[19,22],[43,50]]`）。

## matmul_macro.pasm —— 矩阵乘法（@block 宏复用）

把「逐元素乘」封装成 `@block` 宏。注释里点出一个设计现状：`@private` 私有临时区
未落地前，宏无法封装「既读又写的临时区」（写独占禁止 in-place），故归约仍由调用者做。
