; example_orderauto.pasm —— @order_auto 标注示例
; 块内允许「依次写入」的依赖链，后端自动推导执行次序 / 并行化

@@cores(4)

; 各核把自己的数据写入独立的 SM 地址，互不依赖（可并行）
@order_auto(true)
beat fill {
    cp SM[start=100+self,len=1] SM[start=300+self,len=1]
    cp SM[start=200+self,len=1] SM[start=400+self,len=1]
}

; 依次写入：set -> OP -> cp 的 RAW 依赖链
@order_auto(true)
beat step {
    set SM[0] 5
    OP[ADD] SM[start=0,len=1] SM[start=1,len=1] SM[start=2,len=1]
    cp SM[start=2,len=1] SM[start=10,len=1]
}
