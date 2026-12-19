; lib1：一个模块，有顶层 beat（被合并后地址整体重定位）
beat lib_step {
    set SM[100] 5
    OP[ADD(DWORD,DWORD->DWORD)] SM[start=100,len=1] SM[start=100,len=1] SM[start=101,len=1]
}
