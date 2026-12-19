; matmul_macro.pasm —— 用 @block 宏复用「逐元素乘」的矩阵乘法
;
; 与 matmul.pasm 同样的 2×2 例子，但把「A 行 × B 列」封装成宏。
;
; 注意一个设计现状：点积 = 逐元素乘 + 归约，中间需要一个乘积临时区。
; 宏的 in/out 参数只能「只读（in）或只写（out）」，无法表达「既读又写的临时区」
; （写独占禁止 in-place）。所以这里宏只能封装「乘」这一步，归约由调用者做。
; 等 @private 私有临时区落地后，宏才能干净地封装完整点积（见 notes/note2.md issue04）。
delta_t=1.us

@block mul_row(in a_row, in b_col, out prod) {
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=a_row,len=2] SM[start=b_col,len=2] SM[start=prod,len=2]
}

beat matmul {
    ; ---- 初始化 A / B ----
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    set SM[10] 5
    set SM[11] 6
    set SM[12] 7
    set SM[13] 8

    ; ---- 收集 B 的两列到连续区 ----
    cp SM[start=10,len=1] SM[start=30,len=1]
    cp SM[start=12,len=1] SM[start=31,len=1]
    cp SM[start=11,len=1] SM[start=32,len=1]
    cp SM[start=13,len=1] SM[start=33,len=1]

    ; ---- 点积：乘（宏）+ 归约（调用者）----
    @mul_row(0, 30, 40)
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=40,len=2] SM[start=20,len=1]   ; C[0][0]

    @mul_row(0, 32, 42)
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=42,len=2] SM[start=21,len=1]   ; C[0][1]

    @mul_row(2, 30, 44)
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=44,len=2] SM[start=22,len=1]   ; C[1][0]

    @mul_row(2, 32, 46)
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=46,len=2] SM[start=23,len=1]   ; C[1][1]

    HALT
}
