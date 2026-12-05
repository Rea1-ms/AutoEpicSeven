# 素材暂存

`asset_archive.py`（素材暂存工具）用于把已不用的源图片移动到当前工作树的 `.cache/unused-assets`（闲置素材目录），保留语言和模块目录，并记录原路径、暂存路径、字节数与内容校验值。

在当前工作树根目录使用已有虚拟环境解释器。`move`（预览暂存）接收仓库相对路径或通配符，默认只打印清单。要执行这批移动，加上 `--save-plan`（保存预览），核对每条源路径、目标路径和校验值后，把 `preview`（预览文件路径）传给 `apply`（按清单移动）。

```powershell
$plan = .\.venv\Scripts\python.exe -B -m dev_tools.assets.asset_archive move 'assets/<语言>/<模块>/*.png' --save-plan | ConvertFrom-Json
$plan.files | Format-List
.\.venv\Scripts\python.exe -B -m dev_tools.assets.asset_archive apply $plan.preview
```

执行时只读取已保存的预览，后来新增的匹配图片留在原处。移动前会核对整批路径和内容，发现目标已存在、源图变更或缺失时整批停止。实际移动进度记录在 `manifest`（执行清单路径）中，移动中断后可查看逐项状态。

使用 `verify`（核对暂存）子命令和清单路径，可以重新检查图片内容。上一批骑士团搜索图的清单也兼容，例如：

```powershell
.\.venv\Scripts\python.exe -B -m dev_tools.assets.asset_archive verify '.cache/unused-assets/knights-shop-search-20261007.json'
```

这批17张原图仍位于此前指定的暂存目录；工具不会再次搬动它们。工具测试只创建模拟素材文件，测试产物保留在忽略目录中，可由用户手动清理。
