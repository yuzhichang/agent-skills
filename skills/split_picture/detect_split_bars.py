#!/usr/bin/env python3
"""
检测图片中的分隔条位置

Dependencies:
    - Pillow
    - numpy
"""
from PIL import Image
import numpy as np
import sys

def detect_split_bars(image_path, gray_threshold=210, min_thickness=10, interval=1793, first_split_pos=1800):
    """
    检测图片中的分隔条

    Args:
        image_path: 图片路径
        gray_threshold: 灰度阈值（低于此值认为是暗色）
        min_thickness: 最小线条厚度
        interval: 预期间隔
        first_split_pos: 第一个分隔条的大致位置

    Returns:
        分隔条结束位置列表
    """
    img = Image.open(image_path)
    img_array = np.array(img)

    height, width = img_array.shape[:2]
    print(f"图片尺寸: {width}x{height}")
    print(f"检测参数: 灰度阈值<{gray_threshold}, 最小厚度>={min_thickness}px, 间隔≈{interval}px\n")

    if len(img_array.shape) == 3:
        gray = np.mean(img_array, axis=2).astype(np.uint8)
    else:
        gray = img_array

    # 在预期位置附近搜索
    expected_positions = []
    pos = first_split_pos
    while pos < height:
        expected_positions.append(pos)
        pos += interval

    found_splits = []

    for i, expected_pos in enumerate(expected_positions, 1):
        search_range = 200
        start = max(0, expected_pos - search_range)
        end = min(height, expected_pos + search_range)

        # 找出所有符合条件的连续区域
        dark_regions = []
        in_region = False
        region_start = 0

        for y in range(start, end):
            row_mean = np.mean(gray[y, :])

            if row_mean < gray_threshold:
                if not in_region:
                    in_region = True
                    region_start = y
            else:
                if in_region:
                    thickness = y - region_start
                    if thickness >= min_thickness:
                        region_gray = np.mean(gray[region_start:y, :])
                        dark_regions.append({
                            'start': region_start,
                            'end': y,
                            'thickness': thickness,
                            'mean_gray': region_gray
                        })
                    in_region = False

        # 选择最接近预期位置的区域
        if dark_regions:
            closest = min(dark_regions, key=lambda r: abs((r['start']+r['end'])//2 - expected_pos))
            found_splits.append(closest['end'])
            print(f"分隔条 {i}: 预期Y={expected_pos}, "
                  f"找到 Y={closest['start']}-{closest['end']}, "
                  f"厚度={closest['thickness']}px, "
                  f"灰度={closest['mean_gray']:.1f}")
        else:
            print(f"分隔条 {i}: 预期Y={expected_pos}, 未找到符合条件的分隔条")

    return found_splits

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python detect_split_bars.py <图片路径> [灰度阈值] [最小厚度] [间隔] [第一个位置]")
        print("\n参数说明:")
        print("  灰度阈值: 默认210 (低于此值认为是暗色)")
        print("  最小厚度: 默认10px")
        print("  间隔: 默认1793px")
        print("  第一个位置: 默认1800px")
        print("\n示例:")
        print("  python detect_split_bars.py image.jpg")
        print("  python detect_split_bars.py image.jpg 200 8 1800 1700")
        sys.exit(1)

    image_path = sys.argv[1]
    gray_threshold = int(sys.argv[2]) if len(sys.argv) > 2 else 210
    min_thickness = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    interval = int(sys.argv[4]) if len(sys.argv) > 4 else 1793
    first_split_pos = int(sys.argv[5]) if len(sys.argv) > 5 else 1800

    print("=" * 80)
    print("检测分隔条位置")
    print("=" * 80)
    print()

    positions = detect_split_bars(image_path, gray_threshold, min_thickness, interval, first_split_pos)

    print()
    print("=" * 80)
    print(f"检测完成！")
    print(f"分隔条结束位置: {positions}")
    print()
    print("使用这些位置生成PDF:")
    print(f"  python split_to_pdf.py")
    print("=" * 80)
