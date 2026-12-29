; 简单加法：5 + 7 = 12（sum 写 MB[108]，ovf 写 MB[112]）
TB[start=0,len=0] set.DWORD 5 OUT MB[start=100,len=4]
TB[start=0,len=0] set.DWORD 7 OUT MB[start=104,len=4]
TB[start=0,len=0] ADD.DWORD IN MB[start=100,len=8] OUT MB[start=108,len=5]
