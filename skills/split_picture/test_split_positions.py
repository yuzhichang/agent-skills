#!/usr/bin/env python3
"""
测试不同的分割位置，生成第一页预览
用于确认分隔条的准确位置

Dependencies:
    - Pillow
"""
from PIL import Image

def save_first_page(image_path, split_y, output_path):
    """
    在指定位置分割，只保存第一页

    Args:
        image_path: 输入图片路径
        split_y: 分割位置的Y坐标
        output_path: 输出图片路径
    """
    img = Image.open(image_path)
    img_width, img_height = img.size

    # 裁剪第一页
    box = (0, 0, img_width, split_y)
    first_page = img.crop(box)

    # 保存为图片
    first_page.save(output_path)
    print(f"已保存: {output_path}")

    return first_page.size

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("用法: python test_split_positions.py <图片路径> <位置1> [位置2] [位置3] ...")
        print("\n示例:")
        print("  python test_split_positions.py image.jpg 1750 1800 1850")
        sys.exit(1)

    image_path = sys.argv[1]
    test_positions = [int(pos) for pos in sys.argv[2:]]

    print(f"测试图片: {image_path}")
    print(f"测试位置: {test_positions}\n")

    print("生成测试图片：\n")
    print(f"{'位置Y':<12} {'宽度':<10} {'高度':<10} {'文件名'}")
    print("=" * 70)

    import os

    # 获取图片所在目录，将测试图片保存到同一目录
    image_dir = os.path.dirname(image_path)
    if not image_dir:
        image_dir = '.'

    for pos in test_positions:
        output_path = os.path.join(image_dir, f"test_first_page_{pos}.jpg")
        width, height = save_first_page(image_path, pos, output_path)
        print(f"{pos:<12} {width:<10} {height:<10} {output_path}")
