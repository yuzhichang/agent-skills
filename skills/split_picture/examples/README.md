# Examples

本目录包含split_picture skill的使用示例。

## 示例图片

### 校本18_24答案.jpg

一张典型的长截图，包含5个灰色分隔条。

**图片特征：**
- 尺寸：1260x9879像素
- 分隔条特征：
  * 厚度：10-12px
  * 灰度：约204（相比白色背景255明显偏低）
  * 间隔：约1793px
  * 位置：Y=1789-1801, 3582-3594, 5375-5387, 7168-7180, 8961-8973

**使用方法：**

```bash
cd ~/.claude/skills/split_picture

# 方法1: 自动检测
.venv/bin/python detect_split_bars.py examples/校本18_24答案.jpg

# 方法2: 直接使用已知位置生成PDF
.venv/bin/python split_to_pdf.py examples/校本18_24答案.jpg examples/校本18_24答案.pdf 1801 3594 5387 7180 8973

# 方法3: 测试不同位置
.venv/bin/python test_split_positions.py examples/校本18_24答案.jpg 1750 1800 1850
```

**预期输出：**
- 6页A4大小PDF
- 每页尺寸：2480x3508像素（300dpi）
- 前5页内容垂直居中
- 第6页内容靠上对齐

## 添加你自己的示例

如果你有其他类型的长截图需要处理，可以：

1. 将图片复制到本目录
2. 运行检测脚本分析分隔条特征
3. 记录参数设置作为新的示例

```bash
# 分析你的图片
.venv/bin/python detect_split_bars.py examples/your_image.jpg > examples/your_image_analysis.txt
```
