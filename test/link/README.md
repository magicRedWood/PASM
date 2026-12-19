# link 链接器样例

## 1. beat 拼接 + 地址重定位（PASMfile）

`main.pasm` + `lib1.pasm`，演示地址重定位（`addr_offset`）+ 相位偏移（`time_offset`）。

```console
python impl/linker.py test/link/PASMfile
```

注意：`main.pasm` 最后一个 beat 含 `HALT`，会截断被合并的 `lib1` beat
（串行拼接模型的已知矛盾，见 `notes/note2.md` 的「链接器原型实践」一节）。

## 2. 宏合并（macro_PASMfile）

`macro_main.pasm`（调用 `@dot`）+ `macro_lib.pasm`（定义 `@macro dot` + `@private`），
演示宏 + 私有区跨文件合并。链接器先收集全部宏名，再解析主文件，使跨文件宏调用能被识别。

```console
python impl/linker.py test/link/macro_PASMfile
```

生成 `macro_merged.pasm`，运行后 `C[20..23] = [19, 22, 43, 50]`。
