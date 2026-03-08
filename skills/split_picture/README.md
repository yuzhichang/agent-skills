# Split Picture - Scripts

将长截图按照分隔条分割为多页PDF的脚本集合。

## 快速开始

查看 `examples/` 目录获取完整示例：

```bash
# 运行演示脚本
cd examples && ./demo.sh

# 或手动处理示例图片
cd ~/.claude/skills/split_picture
uv run python detect_split_bars.py examples/校本18_24答案.jpg
uv run python split_to_pdf.py examples/校本18_24答案.jpg examples/校本18_24答案.pdf 1801 3594 5387 7180 8973
```

## 脚本说明

### 1. detect_split_bars.py - 检测分隔条位置

自动检测图片中的分隔条位置。

**用法：**
```bash
# 使用默认参数
uv run python detect_split_bars.py 图片.jpg

# 自定义参数
uv run python detect_split_bars.py 图片.jpg 灰度阈值 最小厚度 间隔 第一个位置

# 示例
uv run python detect_split_bars.py image.jpg 200 8 1800 1700
```

**参数说明：**
- `灰度阈值`: 默认210，低于此值认为是暗色（分隔条）
- `最小厚度`: 默认10px，分隔条的最小厚度
- `间隔`: 默认1793px，两个分隔条之间的预期间隔
- `第一个位置`: 默认1800px，第一个分隔条的大致位置

### 2. test_split_positions.py - 测试分割位置

生成不同位置的测试图片，用于确认分隔条的准确位置。

**用法：**
```bash
uv run python test_split_positions.py 图片.jpg 位置1 位置2 位置3 ...

# 示例：测试1750、1800、1850三个位置
uv run python test_split_positions.py image.jpg 1750 1800 1850
```

会生成多个 `test_first_page_*.jpg` 文件，查看哪个位置准确命中分隔条。

### 3. split_to_pdf.py - 生成PDF

根据指定的分割位置生成A4大小的PDF。

**用法：**

首先编辑脚本中的参数：
```python
# 修改以下变量
image_path = "你的图片.jpg"
split_positions = [1801, 3594, 5387, 7180, 8973]  # 分割位置
output_pdf_path = "输出.pdf"  # 输出文件名
```

然后运行：
```bash
uv run python split_to_pdf.py
```

**可选参数：**
- `target_size`: 目标页面大小，默认 (2480, 3508) = A4 @ 300dpi
  - A4 @ 300dpi: (2480, 3508)
  - A4 @ 150dpi: (1240, 1754)
  - Letter @ 300dpi: (2550, 3300)

## 工作流程

### 方法1：自动检测（推荐）

```bash
# 步骤1: 检测分隔条位置
uv run python detect_split_bars.py 图片.jpg

# 步骤2: 将检测到的位置填入 split_to_pdf.py

# 步骤3: 生成PDF
uv run python split_to_pdf.py
```

### 方法2：手动测试

```bash
# 步骤1: 生成测试图片
uv run python test_split_positions.py 图片.jpg 1750 1800 1850

# 步骤2: 查看测试图片，确认准确位置

# 步骤3: 使用准确位置生成PDF
# 编辑 split_to_pdf.py，设置正确的 split_positions
uv run python split_to_pdf.py
```

## 依赖安装

```bash
# 脚本使用 uv run 自动管理依赖，首次运行时会自动安装
# 如需手动安装：
uv pip install Pillow numpy
```

## 示例

完整的处理流程示例：

```bash
# 1. 检测分隔条
uv run python detect_split_bars.py 校本18_24答案.jpg

# 输出示例：
# 分隔条 1: 预期Y=1800, 找到 Y=1789-1801, 厚度=12px, 灰度=204.0
# 分隔条 2: 预期Y=3593, 找到 Y=3582-3594, 厚度=12px, 灰度=204.0
# ...
# 分隔条结束位置: [1801, 3594, 5387, 7180, 8973]

# 2. 编辑 split_to_pdf.py，设置位置
# split_positions = [1801, 3594, 5387, 7180, 8973]

# 3. 生成PDF
uv run python split_to_pdf.py

# 输出：校本18_24答案_correct.pdf
```

## 常见问题

**Q: 检测不到分隔条？**
- 降低 `gray_threshold`（如改为200、190）
- 降低 `min_thickness`（如改为5、3）
- 增大 `search_range`（修改脚本中的200为更大值）

**Q: 检测位置不准确？**
- 使用 `test_split_positions.py` 生成测试图片确认
- 手动调整 `split_positions`
- 检查分隔条的特征是否符合预期

**Q: PDF页面太小/太大？**
- 修改 `target_size` 参数
- 300dpi适合打印，150dpi适合屏幕查看

**Q: 最后一页显示不正常？**
- 脚本会自动检测最后一页并放在顶部
- 如果内容仍然很少，可以手动调整最后一个分割位置
