一种定制的并行汇编语言 PASM 
用来作为中间层语言，以便于进一步编译
或者优化或者实现为真实的机器上的汇编语言，或者llm,wasm这样的后端。

机器模型，机器由共享内存和CPU核构成。
其中共享内存是连续的空间，其容量无限制。
cpu核数量无限制。
各cpu采取统一时隙信号（一个时隙=一个基准时钟节拍，暂定为1ps）。
基本运算方式为cpu直接读写共享内存，
cpu从共享内存读操作数，计算，
将结果写回共享内存。
共享内存->cpu计算->共享内存。

并假定拷贝和运算的速度都极快，可以认为其时间为0.

主要的语句有
set SM[1024] 0x01
OP[ADD] SM[start=0x0110,len=1] SM[start=0x0111,len=1] SM[start=0x0112,len=1]

新增一条并行计算指令
PARALLEL.OP[ADD(BYTE,BYTE->BYTE),count=20] SM[start=0x0110,len=20] SM[start=0x0210,len=20] SM[start=0x0310,len=20]
可以并行执行这些加法

另外允许标注语法，就是在指令之前放一个@标注，以便于实现者获得更多的信息以便于实现的时候进行优化或者调整。
可以是一些限制，也可以是一个信息
如果是@@表示修饰整个文件
例如
@rearrange(false)
set SM[1024] 0x03

或者
@@inc_ver(1.0)


;之后为注释


内置的指令

逐个时隙进行编程
csu:{
set SM[1024] 0x01
OP[ADD] SM[start=0x0110,len=1] SM[start=0x0111,len=1] SM[start=0x0112,len=1]
	
};

csu:{
set SM[1024] 0x01
OP[ADD] SM[start=0x0110,len=1] SM[start=0x0111,len=1] SM[start=0x0112,len=1]
	
};
