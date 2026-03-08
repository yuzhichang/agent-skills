#!/bin/bash
# 示例：处理校本18_24答案.jpg

echo "==================================="
echo "Split Picture - 示例演示"
echo "==================================="
echo ""

cd "$(dirname "$0")/.."

echo "步骤1: 检测分隔条位置"
echo "-------------------"
.venv/bin/python detect_split_bars.py examples/校本18_24答案.jpg

echo ""
echo "步骤2: 生成PDF"
echo "-------------------"
.venv/bin/python split_to_pdf.py examples/校本18_24答案.jpg examples/校本18_24答案.pdf 1801 3594 5387 7180 8973

echo ""
echo "==================================="
echo "完成！输出文件: examples/校本18_24答案.pdf"
echo "==================================="
