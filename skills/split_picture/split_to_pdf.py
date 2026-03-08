#!/usr/bin/env python3
"""
根据检测到的分割线位置，将长图分割为PDF

Dependencies:
    - Pillow
"""
from PIL import Image

def split_image_by_positions(image_path, output_pdf_path, split_positions, target_size=(2480, 3508)):
    """
    按照指定的位置分割图片并保存为PDF，所有页面缩放到A4大小

    Args:
        image_path: 输入图片路径
        output_pdf_path: 输出PDF路径
        split_positions: 分割位置的Y坐标列表（不包括0和总高度）
        target_size: 目标A4尺寸（默认2480x3508像素，对应300dpi的A4）
    """
    img = Image.open(image_path)
    img_width, img_height = img.size

    print(f"原始图片尺寸: {img_width}x{img_height}")
    print(f"分割位置: {split_positions}")
    print(f"目标A4尺寸: {target_size[0]}x{target_size[1]}")

    # 构建完整的分割点列表（包括起点和终点）
    all_splits = [0] + split_positions + [img_height]

    # 分割图片并缩放到A4大小
    split_images = []
    for i in range(len(all_splits) - 1):
        top = all_splits[i]
        bottom = all_splits[i + 1]
        height = bottom - top

        print(f"\n页 {i+1}: Y={top} -> Y={bottom}, 原始高度={height}px")

        # 裁剪图片
        box = (0, top, img_width, bottom)
        split_img = img.crop(box)

        # 等比例缩放到A4大小
        # 计算缩放比例（保持宽高比）
        width_ratio = target_size[0] / img_width
        height_ratio = target_size[1] / height
        scale_ratio = min(width_ratio, height_ratio)

        new_width = int(img_width * scale_ratio)
        new_height = int(height * scale_ratio)

        print(f"  缩放: {scale_ratio:.4f}, 新尺寸: {new_width}x{new_height}")

        # 使用高质量缩放
        split_img = split_img.resize((new_width, new_height), Image.Resampling.LANCZOS)

        # 创建A4大小的白色背景
        a4_page = Image.new('RGB', target_size, 'white')

        # 计算放置位置
        paste_x = (target_size[0] - new_width) // 2  # 水平居中

        # 判断是否是最后一页且内容较少（高度小于A4高度的60%）
        is_last_page = (i == len(all_splits) - 2)
        if is_last_page and new_height < target_size[1] * 0.6:
            # 最后一页内容少，放在顶部
            paste_y = 0
            print(f"  最后一页内容较少，放在顶部")
        else:
            # 其他页面垂直居中
            paste_y = (target_size[1] - new_height) // 2

        a4_page.paste(split_img, (paste_x, paste_y))
        split_images.append(a4_page)

    # 保存为PDF
    if split_images:
        split_images[0].save(
            output_pdf_path,
            save_all=True,
            append_images=split_images[1:],
            resolution=300
        )
        print(f"\n✓ PDF已保存到: {output_pdf_path}")
        print(f"  共 {len(split_images)} 页，每页大小: {target_size[0]}x{target_size[1]}")

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python split_to_pdf.py <图片路径> [输出PDF路径] [位置1] [位置2] ...")
        print("\n示例:")
        print("  python split_to_pdf.py image.jpg output.pdf 1801 3594 5387 7180 8973")
        print("\n如果不指定位置，将使用默认值")
        sys.exit(1)

    image_path = sys.argv[1]
    output_pdf_path = sys.argv[2] if len(sys.argv) > 2 else "output.pdf"

    # 使用命令行传入的位置，或使用默认值
    if len(sys.argv) > 3:
        split_positions = [int(pos) for pos in sys.argv[3:]]
    else:
        # 默认值（基于校本18_24答案.jpg的分析结果）
        # 分隔条特征: 厚度10-12px, 灰度约204, 间隔约1793px
        split_positions = [1801, 3594, 5387, 7180, 8973]

    split_image_by_positions(image_path, output_pdf_path, split_positions)
