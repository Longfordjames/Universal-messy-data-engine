MessyData 本地版

先解压整个文件夹。程序自带 Python，无需安装依赖。

Windows x64    双击 MessyData.exe
macOS 芯片为 Apple Silicon    双击 MessyData.app
Linux x64      在解压目录打开终端，运行 ./MessyData

浏览器会打开本机网页并载入 orders.csv 示例。可选择自己的 UTF-8 CSV，
调整参数后下载 CSV 或 JSONL。JSONL 含原始数据，请妥善保存。
只有主动选择 USGS 快照才会联网获取公开数据。上传的 CSV 在本机处理。

用完请点击网页中的退出按钮。只关标签页可能使服务继续运行。
误关时可从浏览器历史重新打开刚才的本机地址，再点击退出。

命令行也可单独使用。在解压目录打开终端，输出文件请使用新文件名。
网页复制的命令如以 python -m messy_data 开头，可将这段替换为 ./messy-data。
Windows PowerShell 用 .\messy-data.exe 代替 ./messy-data。

./messy-data --csv examples/orders.csv --seed 42 --fault-percent 50 --format csv --output dirty.csv
./messy-data fetch --output observations.csv
./messy-data --help

这些测试构建未经发布者签名。macOS 包使用本机临时签名（ad hoc），未获 Apple 公证。
系统可能拦截启动。请核对下载来源及压缩包 SHA-256，遵守系统安全提示。
运行时组件的版权与许可见 licenses 文件夹。
