# pyc反编译器

一个 Windows 拖拽式 `.pyc` 反编译工具。把 `.pyc` 文件拖到 `pyc反编译器.exe` 上，程序会直接在桌面生成同名 `.py` 源码文件。

## 用法

1. 拖入一个或多个 `.pyc` 文件。
2. 也可以拖入文件夹，程序会递归处理里面的 `.pyc`。
3. 输出文件会写到当前 Windows 桌面。
4. 反编译失败时，桌面会生成 `*.decompile_failed.txt`，里面包含各后端的错误信息。

## 反编译后端

程序会依次尝试：

1. `pycdc.exe`
2. `decompyle3`
3. `uncompyle6`

`.pyc` 反编译不是百分百可逆。遇到混淆、损坏文件、新版语法或不完整字节码时，生成的源码可能需要人工修正。

## 重新打包

在项目目录运行：

```powershell
.\build.ps1
```

生成的 exe 位于：

```text
dist\pyc反编译器.exe
```
