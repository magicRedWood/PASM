; 计数循环：MB[0] 从 3 减到 0，然后写 MB[32]=100
TB[start=0,len=0] set.DWORD 3 OUT MB[start=0,len=4]
TB[start=0,len=0] set.DWORD 1 OUT MB[start=4,len=4]
loop:
TB[start=0,len=0] BEZ.DWORD MB[start=0,len=4] done
TB[start=0,len=0] SUB.DWORD IN MB[start=0,len=8] OUT MB[start=16,len=5]
TB[start=0,len=0] cp IN MB[start=16,len=4] OUT MB[start=0,len=4]
TB[start=0,len=0] JMP loop
done:
TB[start=0,len=0] set.DWORD 100 OUT MB[start=32,len=4]
