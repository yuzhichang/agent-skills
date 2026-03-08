# Split Picture

将长截图按照分隔条分割为多页PDF的工具。

## When to use

当你有一张长截图（如网页截图、聊天记录、文档扫描件等），其中包含重复的分隔条或分页标记，需要将其分割为多个标准尺寸的PDF页面时使用。

## Workflow

### Phase 1: Analyze the split bars

1. **Ask user about the image**
   - 了解图片的基本信息：尺寸、来源、内容类型
   - 询问分隔条的特征：颜色、厚度、大致间隔等

2. **Generate test pages**
   - 根据用户提供的大致位置，生成3-5个不同位置的测试图片
   - 让用户查看哪个位置准确命中分隔条
   - 例如：如果在1800px附近，生成1750、1800、1850三个位置的测试图片

3. **Analyze split bar features**
   - 使用详细的像素分析，归纳分隔条的特征：
     * 灰度/颜色特征
     * 厚度（像素宽度）
     * 间隔规律
     * 边缘特征

### Phase 2: Detect all split positions

根据Phase 1确定的特征，使用检测脚本。

典型的分隔条特征：
- **灰度**: 180-210 (相比白色背景255明显偏低)
- **厚度**: 10-12px (或根据实际情况调整)
- **间隔**: 约1793-2000px (根据实际情况调整)
- **形状**: 水平贯穿整行，边缘清晰

### Phase 3: Generate PDF

使用检测到的位置生成PDF，确保：

1. **所有页面统一缩放到A4大小**
   - 使用等比例缩放保持内容不变形
   - 目标尺寸：2480x3508像素 (300dpi的A4)

2. **智能布局**
   - 前5页：内容垂直居中
   - 最后一页：如果内容较少（<60%页面高度），放置在顶部

3. **高质量输出**
   - 使用LANCZOS算法进行图片缩放
   - DPI设置为300
   - 白色背景填充

## Scripts

本skill包含以下脚本：

1. **split_to_pdf.py** - 主脚本：根据指定位置分割图片并生成A4大小的PDF
2. **test_split_positions.py** - 测试脚本：生成不同位置的测试图片
3. **detect_split_bars.py** - 检测脚本：自动检测图片中的分隔条位置

## Usage Example

```bash
# 步骤1: 生成测试图片（如果不确定分隔条位置）
uv run python test_split_positions.py

# 步骤2: 检测所有分隔条位置
uv run python detect_split_bars.py

# 步骤3: 生成最终PDF
uv run python split_to_pdf.py
```

## Tips

1. **首次使用新图片时**：
   - 先用test_split_positions脚本生成几个测试位置
   - 让用户确认哪个位置准确
   - 再用detect脚本分析该位置的像素特征

2. **调整检测参数**：
   - `gray_threshold`: 根据分隔条的实际灰度调整（180-220）
   - `min_thickness`: 根据分隔条厚度调整（通常3-15px）
   - `interval`: 根据实际间隔调整（通常1500-2000px）
   - `search_range`: 搜索范围（通常±150-200px）

3. **处理特殊情况**：
   - 如果分隔条不是纯色，降低gray_threshold
   - 如果分隔条厚度不均匀，降低min_thickness
   - 如果间隔不规律，可能需要手动指定位置

4. **输出质量**：
   - DPI=300适合打印
   - DPI=72适合屏幕查看
   - 使用LANCZOS缩放保证质量

## Requirements

- Python 3.x
- Pillow库
- numpy库（用于像素分析）

## Installation

```bash
# 使用uv
uv pip install Pillow numpy

# 或使用venv
python3 -m venv venv
source venv/bin/activate
pip install Pillow numpy
```
