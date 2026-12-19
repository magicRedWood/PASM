; macro_lib.pasm —— 被合并的宏模块：定义 @macro dot（带 @private 私有区）
@macro dot(in a_row, in b_col, out dst) {
    @private prod = 2
    PARALLEL.OP[MUL(BYTE,BYTE->WORD),count=2] SM[start=a_row,len=2] SM[start=b_col,len=2] SM[start=prod,len=2]
    REDUCE.OP[SUM(WORD->WORD),count=2] SM[start=prod,len=2] SM[start=dst,len=1]
}
