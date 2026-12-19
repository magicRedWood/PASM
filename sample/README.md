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

## matmul_macro.pasm —— 矩阵乘法（@macro 宏 + @private 私有区）

用 `@macro dot` 封装完整「点积」（逐元素乘 + 归约），中间乘积用 `@private` 私有临时区——
私有区既读又写，每次宏调用展开时分配独立地址、互不冲突。这是 `@private` 落地后的标准写法。

```console
python impl/pasm.py sample/matmul_macro.pasm
```

期望输出同上 `C[20..23] = [19, 22, 43, 50]`。
