# 可选本地文字识别

常规安装和自动化任务仍用 pponnxcr（原识别库）2.0。手动比较时可单独创建 RapidOCR（可选识别库）3.10.1 对象，直接使用原包内的三代检测、识别权重和字典。保留原来的裁片、排序和结果类型，不接共享服务。缺包、模型不符或推理失败会抛出异常，不自动换回旧对象。

## 安装和调用

在已有的项目开发环境下另选一个空目录安装。以下命令适用于本项目的 Windows（视窗系统）和 Python（解释器）3.10，使用项目已有的图像库和推理库。不要把另一个图像库安装到同一环境。可选目录只加到本次进程的模块搜索路径中。

```powershell
uv pip install --python .venv/Scripts/python.exe --target .cache/rapidocr-local --no-deps rapidocr==3.10.1 omegaconf==2.3.0 colorlog==6.9.0 antlr4-python3-runtime==4.9.3
$env:PYTHONPATH = (Resolve-Path .cache/rapidocr-local).Path
.venv/Scripts/python.exe -B -c "import rapidocr; print(rapidocr.__file__)"
.venv/Scripts/python.exe -B -m dev_tools.testing.run_offline_tests --suite rapidocr
```

单独开一个终端执行以上命令，关闭终端后恢复原搜索路径。没有安装可选包时，同组用例验证原库和缺包报错，不代表实际调用了新库。安装命令从发行源取包，本次离线复验使用已核对的本地发行文件，见 2026-12-20 记录。

```python
from module.ocr.models import OcrModel
from module.ocr.ocr import Ocr

models = OcrModel(backend='rapidocr')
reader = Ocr(None, lang='cn', name='speed')
reader.model = models.get_by_lang('cn')
# speed_crop is an RGB image of one line.
value = reader.ocr_single_line(speed_crop, direct_ocr=True)
```

同一个对象还可用 ocr_multi_lines（多行识别）和 detect_and_ocr（面板检测识别）。示例未设置按钮区域，面板传入裁片时也需指定 direct_ocr=True（直接使用裁片）。原版全局对象不受影响。用完后释放自建对象和读取器的引用。

## 替换条件

12 月 19 日专题 cdabf8532c6d，总表 8b742203b65a。下表保留纯六代替换的十项历史判断，本次仅移植同权重的可选封装。未把同权重对照、历史试验和本次集成结果合并计分。

| 条件 | 原试验结论 | 依据或缺口 |
| --- | --- | --- |
| 原固定框 | 通过 | 简中 92/92，错放零 |
| 动态面板 | 未过 | 骑士团 9 降至 8，资源 10 降至 8，空读 5 增至 8，整批误检数待核 |
| 独立姓名 | 缺证 | 只有既有区块和三张整图，整图两处错放 |
| 战术视频字段 | 通过 | 49/49，错放零 |
| 四语种实图 | 未过 | 英文 28/31，日文和繁中实图缺证 |
| 耗时 | 缺证 | 档位和干扰不明，不能判断 10% 门槛 |
| 内存 | 缺证 | 单双开采样和档位不能证明峰值 |
| 最终同版全量 | 缺证 | 原试验仅定向 26 项 |
| 去三代及降级 | 缺证 | 隔离试验有恢复证据，也曾重启超时。干净安装、冷启动和预热待验 |
| 成品及双服 | 缺证 | 未打包，未接设备 |

同权重面板已有漏框，原试验的图像库无界面组合、独立六代检测、服务原型和其他实验均未接入。
