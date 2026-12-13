# AstroProcessing-RSI

**把天文摄影的后期做成一个循环：出图（Render）、打分（Score）、迭代（Iterate）。无人值守地驱动 PixInsight，把每一个量得出来的缺陷都报出来，而"这张图好不好"只由作者本人裁决。**

![状态：早期 alpha](https://img.shields.io/badge/status-early%20alpha-orange)
![macOS, Apple Silicon](https://img.shields.io/badge/macOS-Apple%20Silicon-111?logo=apple&logoColor=white)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab?logo=python&logoColor=white)
[![MIT](https://img.shields.io/badge/license-MIT-2ea44f)](../LICENSE)

[English](../README.md) · [架构](architecture.md) · [运行流程](run.md) · [PixInsight 桥接](pixinsight-bridge.md) · [缺陷检查](gates.md) · [参与贡献](../CONTRIBUTING.md)

> **0.2 版搭好了循环的骨架，还不是完整的循环。** `run` 把一组主帧变成一个发布出来的文件夹：一张候选图、每个检查项在
> 这张图上量到的数值、一份审阅单和一份回执。候选图目前只是起点：主帧原样经过一条色调曲线。把它变成值得评判的图的那些
> PixInsight 阶段正在真实数据上验证，会一个一个公开（见[路线图](#路线图)）。

## 为什么做这个

叠加结束，得到的是线性主帧。之后的事情，每个目标仍然要在 PixInsight 里花一个晚上：色彩校准、梯度、反卷积、降噪、
拉伸、调色。本项目把这个晚上做成一个自动的循环，也就是名字里的 RSI：

- **Render（出图）**：在 PixInsight 里无人值守地把线性主帧做成一张图。
- **Score（打分）**：检查项测量这张图的缺陷，返回数字。
- **Iterate（迭代）**：下一次出图针对量出来的问题改。

预处理有标准答案，后期没有：什么算好图，取决于天体、通道、光学系统、视宁度，以及作者想表达什么。所以本项目把两件事分开。

- **量得出来的，就量。** 暗部压死、背景不中性、星点发绿、噪声成团、某一步把高光削掉、坐标对不上：每一种都有一个
  *检查项*（gate），返回一个数。检查项可以否决，不能批准。
- **量不出来的，留给作者。** 没有哪个数字能说一张图是好图。只有人能批准。

代码里处处遵守三条规则：

1. **像素处理交给 PixInsight，无人值守，并且逐项核对。** 每次会话都在一个新的 PixInsight 实例里运行，所有参数都
   显式给出；它保存的每个文件都要读回来核对，核对通过才算完成。
2. **输入只读，输出只新建。** 绝不覆盖任何主帧或成品图。
3. **失败即关闭。** 一项没能执行的检查算失败，绝不算通过。

## 现在能做什么

| | 作用 | 是否需要 PixInsight |
|---|---|---|
| `astro-rsi doctor` | 报告这台机器为 PixInsight 各步骤准备了什么：程序及其模块、RC-Astro 模型、Gaia 与 MARS 数据库、滤镜曲线。 | 需已安装 |
| `astro-rsi preflight` | 读取 Ultra-Fast WBPP 发布的文件夹，按引擎回执里的 SHA-256 核对每张主帧（回执没有记录时会注明），逐通道测量天光、噪声、星点和采样，报告这批数据能呈现什么、不能呈现什么。 | 不需要 |
| `astro-rsi gates` | 测量一张成品图（TIFF、PNG 或 JPEG）的缺陷，并把每个数值与允许范围比较。 | 不需要 |
| `astro-rsi run` | 把一组主帧变成一个新文件夹：一张候选图、每个检查项在它上面量到的数值、一份审阅单，以及一份记下每个数字和每个文件 SHA-256 的回执。这一版的候选图只是起点：一条色调曲线，还没有 PixInsight 阶段。 | 不需要 |
| `astro-rsi verify` | 按回执核对一个已发布的文件夹：回执本身完好，文件夹里的文件与回执记录的一一对应，大小和 SHA-256 都一致。 | 不需要 |
| `astro_rsi.pi`（Python 库） | PixInsight 桥接：在无人值守的实例里运行一组步骤，内置四十多个处理的构造函数。 | 需有授权 |
| [`skills/`](../skills/README.md) | 写给 AI 助手的后期处理经验：成片应该是什么样、怎么做到、怎么检查。 | 不需要 |

## 安装

macOS（Apple Silicon），Python 3.12。

```bash
git clone https://github.com/ShuoleiWang/AstroProcessing-RSI.git
cd AstroProcessing-RSI
make bootstrap
make test
```

`make bootstrap` 创建 `.venv` 并把本包装进去；下文的命令都是 `.venv/bin/astro-rsi`。测试既不需要 PixInsight，
也不需要联网，大约跑两分钟。

### 配置（`doctor` 和桥接需要）

`preflight` 和 `gates` 不需要任何配置，这一版的 `run` 也不需要。PixInsight 相关步骤需要知道这台机器上的东西放在哪里：

```bash
mkdir -p ~/.config/astro-rsi
cp config.example.json ~/.config/astro-rsi/config.json
```

编辑这份拷贝：PixInsight 程序、RC-Astro 文件夹、Gaia DR3、Gaia DR3/SP 和 MARS 数据库文件，以及你的滤镜曲线、
传感器曲线和白参考在 PixInsight 里的名称。也可以用环境变量 `ASTRO_RSI_CONFIG` 指向别处的文件。

授权需要你自己准备：PixInsight，以及用到 RC-Astro 的 BlurXTerminator、NoiseXTerminator、StarXTerminator 的
步骤所需的授权。本项目不包含它们的任何代码。RC-Astro 的设置文件含有授权信息，本项目只对它做复制和逐字节比较，
从不解析、记录或打印它。

## 快速上手

### 1. 这台机器就绪了吗？

```bash
.venv/bin/astro-rsi doctor
```

```text
PixInsight: PixInsight.app version 1.9.5 (1.9.5 Lockhart)
modules: FITS yes, PixelMath yes, IntensityTransformations yes, ColorSpaces yes, ColorCalibration yes, ImageCalibration yes, Gaia yes, GradientCorrection yes, MultiscaleProcessing yes, MaskGeneration yes, Convolution yes, BackgroundModelization yes, NoiseReduction yes, ColorManagement yes, ArcsinhStretch yes, LocalHistogramEqualization yes, Deconvolution yes, TGV yes, Geometry yes, TIFF yes, RCAstroSuite yes
optional modules: GeneralizedHyperbolicStretch yes, DeepSNR yes
RC-Astro models: BlurXTerminator BlurXTerminator.4.mlpackage/BlurXTerminator.5.mlpackage, NoiseXTerminator NoiseXTerminator.3.1.mlpackage, StarXTerminator StarXTerminator.11.mlpackage
RC-Astro settings file: present
databases: Gaia DR3 16/16, Gaia DR3/SP 20/20, MARS 2/2
curves: 'Astronomik UV-IR Block L-2' yes, 'Astronomik Deep Sky R' yes, 'Astronomik Deep Sky G' yes, 'Astronomik Deep Sky B' yes, 'Sony IMX411/455/461/533/571' yes, 'Average Spiral Galaxy' yes
builders not proven on PixInsight 1.9.5: none
doctor: OK (0 problems)
```

缺少的项目会被列为问题，命令返回 1。

### 2. 这批主帧能呈现什么？

把 `preflight` 指向 Ultra-Fast WBPP 发布的文件夹：

```bash
.venv/bin/astro-rsi preflight ~/astro/my-target/output
```

下面是在测试所用的小型合成主帧上的输出（有删节）：

```text
# Preflight

Target: Example Field; channel set LRGB; single field.
Masters: not verified (the engine's receipt records no hashes for them).
Observation dates (exposure-weighted mean of the integrated frames, ...): B MJD 61347.50 (3 frames); ...

| channel | role | hours | frames | sky ADU | noise ADU | stars | FWHM px | FWHM arcsec | ellipticity | saturation ADU | saturated % |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B | blue | 1.92 | 23 | 299.90 | 7.548 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| G | green | 1.83 | 22 | 299.92 | 6.052 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| L | luminance | 1.67 | 20 | 299.95 | 4.993 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |
| R | red | 1.75 | 21 | 299.90 | 6.587 | 150 | 3.08 | 3.08 | 0.002 | n/a | 0.0000 |

Pixel scale 1.0000 arcsec/px; field 0.213 x 0.142 deg (12.8 x 8.5 arcmin).
Sampling: critical (FWHM 3.08 px). Finest scale the data can show is about 3.08 arcsec; structure below that is noise or artefact.
WCS for PixInsight (B, G, L, R; CD signs -+++, SIP): no row reversal needed; TAN-only fit, largest difference from the full solution 1.432 arcsec on a 9x9 grid.
Empty pixels (NaN or zero): B 0.00 %, G 0.00 %, L 0.00 %, R 0.00 %; coverage maps for: B, G, L, R.
Grid: every channel has the same shape and WCS.

Limits of the data:
- Finest resolvable scale is about the star FWHM: 3.08 px = 3.08 arcsec; nothing finer is real detail.
- B: a typical star's S/N is 0.99x its S/N in L (130 stars, same apertures).
...

## Warnings

- none

preflight done: 0 warning(s)
```

别的软件出的主帧没有可供核对的回执；加 `--loose-masters` 仍然可以读取，报告里会注明。每个文件按 FITS 头里的
FILTER 关键字识别滤镜；没有这个关键字时，用 `--channel 文件名=滤镜` 逐个指明要读的文件（此时只读被指明的文件）。

### 3. 这张图有缺陷吗？

```bash
.venv/bin/astro-rsi gates my-picture.tif --pixel-scale 0.65
```

每个测得的数值一行（有删节；这是一张天空略微偏绿的合成图）：

```text
| gate | verdict | value | allowed | samples | detail |
|---|---|---|---|---|---|
| sky_level | NO_RANGE | 0.1018 |  | 2757 | mode of the darkest population (2757 of 3467 star-masked 32 px blocks); ... |
| black_clip | NO_VETO | 0 | - .. 0 | 3840000 | 0 of 3840000 pixels with data have a channel at or below 1/65535 in a group ... |
| black_clip:p0.1 | NO_VETO | 0.09253 | 0.01 .. - | 3840000 | luminance of the darkest 0.1 % of pixels with data |
| white_clip | NO_VETO | 0 | - .. 0 | 3840000 | no pixel with data at 1.0 in all channels |
| sky_neutrality | NO_RANGE | 0.02976 |  | 2757 | sky R:G:B = 0.990:1.030:0.980 of their mean, from 2757 blocks |
| green_stars | NO_RANGE | 0 |  | 394 | 0 of 394 star peaks with G > 1.06 x mean(R, B); median G/mean(R,B) 1.000 |
... (23 rows in all)
gates: 0 veto(es) of 3 judged, 20 measured without a range, 0 not measured; no veto is not approval
```

有三条范围对任何图都成立，始终会被判定：暗部不能压死、暗部下限不能掩盖削波、除星核外不能有烧白。其余的都取决于
题材，所以在你说出自己接受的范围之前，其他数值只报告、不判定：

```json
{
  "sky_level": { "low": 0.06, "high": 0.14, "unit": "display" },
  "sky_neutrality": { "high": 0.02 }
}
```

```bash
.venv/bin/astro-rsi gates my-picture.tif --pixel-scale 0.65 --ranges my-ranges.json
```

```text
| sky_neutrality | VETO | 0.02976 | - .. 0.02 | 2757 | sky R:G:B = 0.990:1.030:0.980 of their mean, from 2757 blocks |
...
gates: 1 veto(es) of 5 judged, 18 measured without a range, 0 not measured (sky_neutrality)
```

每个有范围的数值都测到了并且在范围内时，命令返回 0；有否决时返回 2；没有否决、但有带范围的数值没能测出时返回 3，
所以可以用来给脚本把关。没有否决不等于批准。每个检查项的说明见 [gates.md](gates.md)。

### 4. 从主帧得到第一张候选图

```bash
.venv/bin/astro-rsi run ~/astro/my-target/output --output ~/astro/my-target/candidate-1
```

在同一组合成主帧上的输出（有删节）：

```text
masters: 4 channel(s) measured (LRGB)
candidate: R, G, B through one tone curve
| gate | verdict | value | allowed | samples | detail |
|---|---|---|---|---|---|
| sky_level | NO_RANGE | 0.1001 |  | 553 | mode of the darkest population (553 of 647 star-masked 21 px blocks); ... |
| black_clip | NO_VETO | 0 | - .. 0 | 393216 | 0 of 393216 pixels with data have a channel at or below 1/65535 in a group ... |
... (23 rows in all)
run published candidate-1 (sha256:ee08b4d33d1a): gates: 0 veto(es) of 3 judged, 15 measured without a range, 5 not measured; no veto is not approval
```

新文件夹里有：

| 文件 | 内容 |
|---|---|
| `candidate.tif` | 16 位 TIFF：红、绿、蓝三张主帧（三张不全时用亮度主帧，或仅有的那一张），各自从自己的天光本底出发，经过同一条色调曲线。背景中性、落在 0.10，天光噪声不被削掉。还没有做任何校准、锐化或降噪：它呈现的就是主帧里有什么。 |
| `review.md` | 主帧的情况（preflight 报告）、候选图是怎么做出来的、检查项表格。 |
| `receipt.json` | 这次运行的每一个数字，以及每张主帧和每个输出文件的 SHA-256；采用规范格式，回执的编号就是它自身的哈希。 |
| `valid.npy` | 仅当有像素没有数据时（拼接图的边缘）才有：标出哪里有数据。检查项不统计没有数据的像素。 |

这个文件夹要么完整出现，要么不出现。运行时先写进旁边的 `candidate-1.astro-rsi-staging`，最后一步才改名到位；
运行失败会删掉它，什么也不发布；已存在的文件夹会被拒绝，绝不往里写。`--ranges` 的用法和退出码与 `gates` 相同：
被否决的候选图照样发布，否决记录在案。`--loose-masters` 和 `--channel` 的用法与 `preflight` 相同。各阶段和回执的
说明见 [run.md](run.md)。

之后可以用 `astro-rsi verify ~/astro/my-target/candidate-1` 核对这个文件夹是否仍与回执记录的一致。

### 5. 从 Python 驱动 PixInsight

```python
from pathlib import Path

from astro_rsi.contracts import PiSession
from astro_rsi.pi import load_config, run_session, steps

invert = steps.pixel_math(
    "invert",
    "picture",
    expression="1 - $T",
    symbols="",
    rescale=False,
    truncate=True,
    use_64bit=False,
    new_image=None,
    mask=None,
)
session = PiSession(
    opens={"picture": Path("/abs/path/picture.fits")},
    steps=(invert,),
    saves={"picture": Path("/abs/path/inverted.fits")},  # 这个文件必须尚不存在
)
result = run_session(session, Path("/abs/path/work"), load_config())
print(result.status, result.conclusion)
```

[examples/pixinsight_session.py](../examples/pixinsight_session.py) 是同一件事的可运行脚本，并且会核对结果。
一次会话保证：

- 它在**自己新开的实例**里运行（`-n --automation-mode`），绝不碰你正开着的 PixInsight。旁边有别的实例时它甚至
  不会启动：最多等十分钟让那个实例退出，等不到就拒绝，因为 RC-Astro 的设置文件是共用的。
- **所有参数都显式给出。** 构造函数会设置一个处理的全部参数，结果不取决于 PixInsight 上次用它时记住了什么。
- **保存的每个文件都读回来核对**，与 PixInsight 自己的记录一致才算 `OK`。没写完的文件不会被当成结果。
- **RC-Astro 设置文件在会话前后逐字节一致。** 运行被杀掉时，下一次会话会在启动 PixInsight 之前把它恢复。
  只有另一个 PixInsight 运行期间发生的改动会保持原状。
- 每一条退出路径都打印一行结论；超时或中断会连同 PixInsight 启动的所有进程一起结束。

细节见 [pixinsight-bridge.md](pixinsight-bridge.md)，其中也写了调用方必须知道的 PixInsight 行为（结果会被
不加提示地截断到 [0, 1]；某些 WCS 会被镜像读取）。

## 给 AI 助手的 skill 库

[`skills/`](../skills/README.md) 把后期处理经验写成 AI 助手可以照做的规则：默认流程、星点、天空与背景、
对数据的忠实、交付前的检查、PixInsight 自动化。每条规则都说明不这样做会出什么问题、怎么检查。
规则来自作者认可的成片，以及这些成片收到的评审意见。

支持项目级 skill 的助手在本仓库里打开就能找到它们；其他助手从 [`AGENTS.md`](../AGENTS.md) 开始。
这些 skill 也可以脱离本仓库使用：把某个 skill 文件夹复制到你的助手的 skill 目录即可。

## 各部分如何配合

```mermaid
flowchart LR
    subgraph data [主帧]
        E["Ultra-Fast WBPP 的输出<br/>主帧 + 回执"] --> H["handoff<br/>核对每个哈希"]
        H --> C["conditions<br/>天光、噪声、星点、采样"]
        C --> P["preflight 报告"]
    end
    subgraph bridge [PixInsight 桥接]
        S["PiSession<br/>打开、步骤、保存"] --> R["一个脚本"]
        R --> X[("PixInsight<br/>新的无人值守实例")]
        X --> V["保存的文件<br/>读回并核对"]
    end
    subgraph picture [图像]
        I["TIFF / PNG / JPEG"] --> G["gates"]
        G --> T["数值与否决"]
    end
    C -->|run| K["candidate.tif<br/>一条色调曲线"]
    K --> G
    T -->|run| O["发布的文件夹<br/>候选图、审阅单、回执"]
```

| 模块 | 职责 |
|---|---|
| `contracts.py` | 各模块之间交换的类型。 |
| `handoff.py` | 读取引擎发布的文件夹并核对主帧。 |
| `conditions.py` | 测量主帧：天光、噪声、星点、FWHM、饱和、采样。 |
| `preflight.py` | 报告：数据能呈现什么，以及警告。 |
| `pixels.py` | 为 PixInsight 准备图像：单位映射、它能正确读取的 WCS、只新建不覆盖的文件。 |
| `pi/` | PixInsight 桥接。 |
| `gates/` | 缺陷检查项及其范围。 |
| `run.py` | 运行流程：从主帧到发布的文件夹。 |
| `stretch.py` | 起点候选图用的色调曲线。 |
| `receipt.py` | 回执的规范格式及其编号。 |
| `cli.py` | 命令行。 |

各模块之间的边界见 [architecture.md](architecture.md)。

## 路线图

在真实数据上验证之后，按这个顺序公开：

1. **`run` 的线性阶段**：在色调曲线之前加入 PixInsight 会话（坐标解析核对、分光光度色彩校准、梯度校正、反卷积、
   降噪），每一步都记入回执。
2. **显示渲染**：一套由测量驱动、适用于各类视场的渲染，作者的选择写在一张小卡片上。
3. **更多检查项**：亮星光晕与圆环、拼接缝、锐度突变、与作者认可的图对比。
4. **标准**：取自作者亲自认可的成品图的范围，按天体类型、通道组合和采样区分。

## 开发

```bash
make test    # 测试
make check   # ruff 检查与格式检查、公开目录检查
```

基本规则、如何新增检查项或处理构造函数见 [CONTRIBUTING.md](../CONTRIBUTING.md)，变更记录见
[CHANGELOG.md](../CHANGELOG.md)。

## 与其他软件的关系

这是一个独立项目，不包含 PixInsight 或 RC-Astro 的代码，与 Pleiades Astrophoto、RC-Astro 没有隶属或背书关系；
PixInsight、BlurXTerminator、NoiseXTerminator、StarXTerminator 是各自所有者的产品，需要各自的授权。它读取
[Ultra-Fast WBPP](https://github.com/ShuoleiWang/Ultra-Fast-WBPP) 的输出，也接受其他软件出的线性主帧。

## 许可

[MIT](../LICENSE)。
