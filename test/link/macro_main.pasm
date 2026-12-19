; macro_main.pasm —— 主文件：调用被合并模块的 @dot 宏做 2×2 矩阵乘法
delta_t=1.us

beat matmul {
    set SM[0] 1
    set SM[1] 2
    set SM[2] 3
    set SM[3] 4
    set SM[10] 5
    set SM[11] 6
    set SM[12] 7
    set SM[13] 8

    cp SM[start=10,len=1] SM[start=30,len=1]
    cp SM[start=12,len=1] SM[start=31,len=1]
    cp SM[start=11,len=1] SM[start=32,len=1]
    cp SM[start=13,len=1] SM[start=33,len=1]

    @dot(0, 30, 20)
    @dot(0, 32, 21)
    @dot(2, 30, 22)
    @dot(2, 32, 23)

    HALT
}
